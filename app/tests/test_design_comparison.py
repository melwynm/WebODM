import json
import os
import shutil
import tempfile
from unittest.mock import patch

import numpy as np
import rasterio
from django.contrib.auth.models import User
from django.contrib.gis.geos import Polygon
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase
from rasterio.transform import from_origin

from app.models import Project, ProjectDesignOverlay, Task
from app.plugins import enable_plugin
from app.plugins.worker import run_function_async
from app.services.design_drawings import DesignError, inspect_design, spatial_reference, transform_xy
from app.services.design_surfaces import compare_with_design, elevation_profile
from app.services.geoid import geoid_undulation
from app.tests.classes import BootTestCase
from worker.results import store_task_result

EPSG = 32740 # UTM 40S, Mauritius
WEST, NORTH = 550000.0, 7760100.0
SIZE = 100 # meters
CELL = 0.5


def dxf(*entities):
    lines = ["0", "SECTION", "2", "ENTITIES"]
    for entity in entities:
        lines += [str(v) for v in entity]
    return ("\n".join(lines + ["0", "ENDSEC", "0", "EOF"]) + "\n").encode()


def face(corners, layer="DESIGN"):
    corners = list(corners) + [corners[-1]] * (4 - len(corners))
    result = [0, "3DFACE", 100, "AcDbEntity", 8, layer, 100, "AcDbFace"]
    for i, (x, y, z) in enumerate(corners):
        result += [10 + i, x, 20 + i, y, 30 + i, z]
    return result


def contour(points, z, layer="CONTOURS"):
    result = [0, "LWPOLYLINE", 100, "AcDbEntity", 8, layer, 100, "AcDbPolyline", 90, len(points), 70, 0]
    if z:
        result += [38, z]
    for x, y in points:
        result += [10, x, 20, y]
    return result


def text(x, y, value, z=0, layer="NOTES"):
    return [0, "TEXT", 100, "AcDbEntity", 8, layer, 100, "AcDbText", 10, x, 20, y, 30, z, 40, 2.5, 1, value]


def site(z, layer="DESIGN", west=0, east=SIZE):
    """
    A surface over the site, where z(x, y) is a plane in meters from the lower left corner
    """
    x0, y0 = WEST, NORTH - SIZE
    corner = lambda x, y: (x0 + x, y0 + y, z(x, y))
    return [face([corner(west, 0), corner(east, 0), corner(east, SIZE)], layer),
            face([corner(west, 0), corner(east, SIZE), corner(west, SIZE)], layer)]


def lonlat(*points):
    points = [[WEST + x, NORTH - SIZE + y] for x, y in points]
    return transform_xy(points, spatial_reference(EPSG), spatial_reference(4326)).tolist()


def write_dem(path, heights):
    count = int(SIZE / CELL)
    centers = (np.arange(count) + 0.5) * CELL
    x, y = np.meshgrid(centers, centers[::-1])
    with rasterio.open(path, "w", driver="GTiff", width=count, height=count, count=1, dtype="float32", nodata=-9999,
                       crs="EPSG:{}".format(EPSG), transform=from_origin(WEST, NORTH, CELL, CELL)) as f:
        f.write(heights(x, y).astype(np.float32), 1)


AREA = [(20, 20), (80, 20), (80, 80), (20, 80), (20, 20)] # 3600 m2


class TestDesignServices(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.dem = os.path.join(self.dir, "dsm.tif")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def design(self, content, extension="dxf", epsg=EPSG, layer=None):
        path = os.path.join(self.dir, "design." + extension)
        with open(path, "wb") as f:
            f.write(content)
        return {"path": path, "extension": extension, "epsg": epsg, "layer": layer}

    def compare(self, design, area=AREA, **kwargs):
        return compare_with_design(self.dem, lonlat(*area), design, **kwargs)

    def test_cut_and_fill_against_faces(self):
        # Ground at 50 m; the design rises from 48 m in the west to 52 m in the east
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        result = self.compare(self.design(dxf(*site(lambda x, y: 48 + x * 0.04))), tolerance=0)
        # Each side is a wedge: 30 m wide, 1.2 m high, 60 m long
        self.assertAlmostEqual(result["cut"], 1080, delta=5)
        self.assertAlmostEqual(result["fill"], 1080, delta=5)
        self.assertAlmostEqual(result["net"], 0, delta=5)
        self.assertAlmostEqual(result["area"], 3600, delta=1)
        self.assertAlmostEqual(result["highest"], 1.2, delta=0.02)
        self.assertAlmostEqual(result["lowest"], -1.2, delta=0.02)
        self.assertEqual(result["source"], "faces")
        self.assertEqual(result["coverage"], 1)
        self.assertEqual(result["warnings"], [])
        self.assertTrue(result["image"]["url"].startswith("data:image/png;base64,"))
        south, west = result["image"]["bounds"][0]
        self.assertAlmostEqual(west, lonlat((20, 20))[0][0], delta=1e-4)
        self.assertAlmostEqual(south, lonlat((20, 20))[0][1], delta=1e-4)

    def test_tolerance_and_offset(self):
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        design = self.design(dxf(*site(lambda x, y: 49.96)))
        level = self.compare(design, tolerance=0.05)
        self.assertEqual([level["cut"], level["fill"]], [0, 0])
        self.assertAlmostEqual(level["level_area"], 3600, delta=70)
        self.assertAlmostEqual(self.compare(design, tolerance=0.05, offset=-0.96)["cut"], 3600, delta=70)
        self.assertAlmostEqual(self.compare(design, tolerance=0.05, offset=2.04)["fill"], 7200, delta=140)

    def test_surface_from_contours(self):
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        y0, y1 = NORTH - SIZE, NORTH
        contours = [contour([(WEST + x, y0), (WEST + x, y1)], 45 + x * 0.1) for x in range(0, 101, 10)]
        # A frame and a note at level 0 are not heights
        frame = contour([(WEST - 50, y0 - 50), (WEST + 150, y0 - 50), (WEST + 150, y1 + 50)], 0, "FRAME")
        content = dxf(*contours, frame, text(WEST + 50, y0 + 50, "Platform", 3))
        design = self.design(content)
        result = self.compare(design, tolerance=0)
        # 45 + x / 10 = 50 in the middle: two wedges of 30 x 3 m
        self.assertEqual(result["source"], "points")
        self.assertAlmostEqual(result["cut"], 2700, delta=10)
        self.assertAlmostEqual(result["fill"], 2700, delta=10)

        description, geojson = inspect_design(design["path"], "dxf", EPSG)
        layers = {info["name"]: info for info in description["layers"]}
        self.assertEqual(set(layers), {"CONTOURS", "FRAME", "NOTES"})
        self.assertEqual([layers["CONTOURS"]["min_height"], layers["CONTOURS"]["max_height"]], [45, 55])
        self.assertFalse(layers["FRAME"]["has_heights"] or layers["NOTES"]["has_heights"])
        features = json.loads(geojson)["features"]
        self.assertEqual(len(features), 13)
        self.assertEqual(features[1]["properties"]["Height"], "46")
        self.assertIn("Platform", [f["properties"].get("Text") for f in features])
        self.assertAlmostEqual(features[0]["geometry"]["coordinates"][0][0], lonlat((0, 0))[0][0], places=6)

    def test_contours_with_a_height_attribute(self):
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        features = [{"type": "Feature", "properties": {"ELEV": 49}, "geometry": {"type": "LineString", "coordinates": lonlat((x, 0), (x, 100))}} for x in (0, 50, 100)]
        design = self.design(json.dumps({"type": "FeatureCollection", "features": features}).encode(), "geojson", None)
        self.assertAlmostEqual(self.compare(design)["cut"], 3600, delta=70)

    def test_two_surfaces_need_a_layer(self):
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        content = dxf(*site(lambda x, y: 50, "EXISTING"), *site(lambda x, y: 47, "PROPOSED"))
        self.assertIn("several_surfaces", self.compare(self.design(content))["warnings"])
        result = self.compare(self.design(content, layer="PROPOSED"))
        self.assertEqual(result["warnings"], [])
        self.assertAlmostEqual(result["cut"], 10800, delta=200)

    def test_partial_cover(self):
        write_dem(self.dem, lambda x, y: np.where(y < 50, 50.0, -9999))
        result = self.compare(self.design(dxf(*site(lambda x, y: 49, east=50))))
        self.assertIn("partly_covered", result["warnings"])
        self.assertAlmostEqual(result["coverage"], 0.25, delta=0.01)
        self.assertAlmostEqual(result["cut"], 900, delta=20)
        # Half of this area is outside of the survey
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        design = self.design(dxf(*site(lambda x, y: 49, east=200)))
        result = self.compare(design, [(50, 20), (150, 20), (150, 80), (50, 80), (50, 20)])
        self.assertAlmostEqual(result["coverage"], 0.5, delta=0.01)

    def test_gps_heights(self):
        # Ellipsoidal heights of a ground that is at 50 m above sea level
        longitude, latitude = lonlat((50, 50))[0]
        undulation = float(geoid_undulation(longitude, latitude)[0])
        self.assertLess(undulation, -3)
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0 + undulation))
        design = self.design(dxf(*site(lambda x, y: 49)))
        wrong = self.compare(design)
        self.assertEqual(wrong["warnings"], ["gps_heights"])
        # Also with 2 m of earth to move
        self.assertEqual(self.compare(design, offset=-1)["warnings"], ["gps_heights"])
        self.assertEqual(self.compare(design, survey_heights="gps", offset=-1)["warnings"], [])
        right = self.compare(design, survey_heights="gps")
        self.assertEqual(right["warnings"], [])
        self.assertAlmostEqual(right["median"], 1, delta=0.01)

    def test_geoid(self):
        # Reference values of the NGA EGM96 calculator
        for latitude, longitude, expected in [(38.6281550, 269.7791550, -31.628), (-14.6212170, 305.0211140, -2.969),
                                              (46.8743190, 102.4487290, -43.575), (-23.6174460, 133.8747120, 15.871)]:
            self.assertAlmostEqual(float(geoid_undulation(longitude, latitude)[0]), expected, delta=0.35)
        around = geoid_undulation([179.999, -179.999, 180.001], [0, 0, 0])
        self.assertLess(np.ptp(around), 0.01)

    def test_profile(self):
        write_dem(self.dem, lambda x, y: 50 + x * 0.1)
        dtm = os.path.join(self.dir, "dtm.tif")
        write_dem(dtm, lambda x, y: np.where(x < 90, 49.0, -9999))
        design = self.design(dxf(*site(lambda x, y: 52, east=50)))
        result = elevation_profile({"dsm": self.dem, "dtm": dtm}, lonlat((10, 50), (60, 50), (60, 90)), design, offset=0.5)
        distances = np.array(result["distances"])
        self.assertAlmostEqual(distances[-1], 90, delta=0.01)
        self.assertTrue(np.any(np.abs(distances - 50) < 0.01)) # the corner
        self.assertEqual({len(result[k]) for k in ("dsm", "dtm", "design", "positions")}, {len(distances)})
        at = lambda name, d: result[name][int(np.argmin(np.abs(distances - d)))]
        self.assertAlmostEqual(at("dsm", 20), 53, delta=0.06)
        self.assertAlmostEqual(at("dsm", 80), 56, delta=0.06)
        self.assertEqual(at("dtm", 20), 49)
        self.assertEqual(at("design", 20), 52.5)
        self.assertIsNone(at("design", 45))
        with self.assertRaises(DesignError):
            elevation_profile({"dsm": self.dem}, lonlat((500, 500), (600, 600)))

    def test_unusable_designs(self):
        write_dem(self.dem, lambda x, y: np.full(x.shape, 50.0))
        flat = dxf(contour([(WEST, NORTH), (WEST + 9, NORTH)], 0))
        for content, kwargs in [
            (b"not a drawing", {}),
            (dxf(), {}),
            (flat, {}),
            (dxf(contour([(WEST, NORTH), (WEST + 9, NORTH)], 5)), {}), # a single line
            (dxf(*site(lambda x, y: 50)), {"epsg": None}),
            (dxf(*site(lambda x, y: 50)), {"epsg": 999999}),
            (dxf(*site(lambda x, y: 50)), {"epsg": 32640}), # the other hemisphere
            (dxf(*site(lambda x, y: 50)), {"layer": "OTHER"}),
        ]:
            with self.assertRaises(DesignError, msg=str(kwargs)):
                self.compare(self.design(content, **kwargs))


class TestDesignApi(BootTestCase):
    def setUp(self):
        self.user = User.objects.get(username="testuser")
        self.project = Project.objects.get(owner=self.user)
        self.task = Task.objects.create(project=self.project, name="Survey", epsg=EPSG, public=True)
        corners = lonlat((0, 0), (100, 100))
        self.task.dsm_extent = Polygon.from_bbox(corners[0] + corners[1])
        self.task.save()
        path = self.task.get_asset_download_path("dsm.tif")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_dem(path, lambda x, y: np.full(x.shape, 50.0))
        self.client = Client()
        self.client.login(username="testuser", password="test1234")
        self.viewer = Client()
        self.viewer.login(username="testuser2", password="test1234")
        self.url = "/api/projects/{}/design-overlays/".format(self.project.id)
        enable_plugin("measure")

    def upload(self, content, name="grading.dxf", **data):
        return self.client.post(self.url, dict(data, file=SimpleUploadedFile(name, content)))

    def patch(self, client, overlay, **data):
        return client.patch("{}{}/".format(self.url, overlay["id"]), json.dumps(data), content_type="application/json")

    def test_drawing_overlay(self):
        res = self.upload(dxf(*site(lambda x, y: 49)))
        self.assertEqual(res.status_code, 201, res.content)
        overlay = res.json()
        self.assertEqual([overlay["name"], overlay["extension"], overlay["epsg"]], ["grading", "dxf", EPSG])
        self.assertTrue(overlay["is_map_overlay"])
        self.assertTrue(overlay["details"]["has_heights"])
        self.assertIsNone(overlay["details"]["far_away_m"])

        drawn = json.loads(b"".join(self.client.get(overlay["map_url"]).streaming_content))
        self.assertEqual(len(drawn["features"]), 2)
        self.assertEqual(self.viewer.get(overlay["map_url"]).status_code, 404)
        self.assertEqual(b"".join(self.client.get(overlay["file_url"]).streaming_content), dxf(*site(lambda x, y: 49)))

        # Another coordinate system moves it
        record = ProjectDesignOverlay.objects.get(pk=overlay["id"])
        first = record.map_file.path
        self.assertEqual(self.patch(self.viewer, overlay, epsg=32739).status_code, 404)
        moved = self.patch(self.client, overlay, epsg=32739)
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertGreater(moved.json()["details"]["far_away_m"], 500000)
        self.assertEqual(moved.json()["name"], "grading")
        self.assertFalse(os.path.exists(first))
        self.assertEqual(self.patch(self.client, overlay, epsg=999999).status_code, 400)

        second = ProjectDesignOverlay.objects.get(pk=overlay["id"]).map_file.path
        self.assertTrue(os.path.exists(second))
        self.assertEqual(self.client.delete("{}{}/".format(self.url, overlay["id"])).status_code, 204)
        self.assertFalse(os.path.exists(second))

    def test_refused_drawings(self):
        self.assertIn("file", self.upload(b"no drawing").json())
        Task.objects.filter(project=self.project).update(epsg=None)
        res = self.upload(dxf(*site(lambda x, y: 49)))
        self.assertEqual(res.status_code, 400)
        self.assertIn("epsg", res.json())
        self.assertEqual(self.upload(dxf(*site(lambda x, y: 49)), epsg=EPSG).status_code, 201)

    def test_older_overlays_are_inspected_once(self):
        overlay = self.upload(json.dumps({"type": "FeatureCollection", "features": []}).encode(), "empty.geojson").json()
        self.assertFalse(overlay["details"]["has_heights"])
        self.assertEqual(overlay["map_url"], overlay["file_url"])
        ProjectDesignOverlay.objects.update(details={})
        self.assertIn("error", self.client.get(self.url).json()[0]["details"])
        self.assertIn("error", ProjectDesignOverlay.objects.get().details)

    def run_job(self, client, kind, data):
        def run(*args, **kwargs):
            # Jobs of plugins don't keep their results in tests
            job = run_function_async(*args, **kwargs)
            store_task_result(job.task_id, json.loads(json.dumps(job.get())))
            return job

        with patch("coreplugins.measure.design.run_function_async", run):
            res = client.post("/api/plugins/measure/task/{}/{}".format(self.task.id, kind), json.dumps(data), content_type="application/json")
        if res.status_code != 200:
            return res.status_code, None
        body = res.json()
        if "error" in body:
            return 200, body
        check = client.get("/api/workers/check/{}".format(body["celery_task_id"])).json()
        self.assertEqual(check, {"ready": True})
        return 200, client.get("/api/workers/get/{}".format(body["celery_task_id"])).json()

    def test_comparison_and_profile(self):
        overlay = self.upload(dxf(*site(lambda x, y: 49))).json()
        area = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [lonlat(*AREA)]}}
        status, result = self.run_job(self.client, "design/compare", {"geometry": area, "overlay": overlay["id"]})
        self.assertEqual(status, 200)
        self.assertAlmostEqual(result["output"]["cut"], 3600, delta=70)
        self.assertEqual(result["output"]["tolerance"], 0.05)

        line = {"type": "LineString", "coordinates": lonlat((10, 50), (90, 50))}
        status, result = self.run_job(self.client, "profile", {"geometry": line, "overlay": overlay["id"]})
        self.assertEqual(result["output"]["design"][5], 49)

        # The survey is public, the design is not
        self.assertEqual(self.run_job(self.viewer, "design/compare", {"geometry": area, "overlay": overlay["id"]})[0], 404)
        self.assertEqual(self.run_job(self.viewer, "profile", {"geometry": line, "overlay": overlay["id"]})[0], 404)
        status, result = self.run_job(self.viewer, "profile", {"geometry": line})
        self.assertEqual(result["output"]["dsm"][5], 50)

        for data in [{"geometry": line}, {"geometry": {"type": "Polygon", "coordinates": []}}, {"geometry": area, "offset": "a"},
                     {"geometry": area, "surface": "../x"}]:
            self.assertEqual(self.run_job(self.client, "design/compare", dict(data, overlay=overlay["id"]))[0], 400, data)
        self.assertIn("error", self.run_job(self.client, "design/compare", {"geometry": area, "overlay": overlay["id"], "surface": "dtm"})[1])
