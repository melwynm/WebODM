import json
import os
import tempfile
from unittest import mock

import morecantile
import numpy as np
import rasterio
from django.contrib.auth.models import User
from django.contrib.gis.geos import Polygon
from django.core.files.uploadedfile import SimpleUploadedFile
from guardian.shortcuts import assign_perm
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin
from rest_framework.test import APIClient

from app.models import Project, ProjectClientShare, ProjectMonitoringRun, Task
from app.plugins.functions import enable_plugin, get_plugin_by_name
from app.services.monitoring.payloads import map_bounds
from nodeodm import status_codes
from .classes import BootTestCase


class TestForkSecurity(BootTestCase):
    """
    Access checks of the features that only exist in this fork
    """
    def setUp(self):
        super().setUp()
        self.owner = User.objects.get(username="testuser")
        self.viewer = User.objects.get(username="testuser2")
        self.project = Project.objects.create(owner=self.owner, name="Fork security")
        assign_perm("view_project", self.viewer, self.project)

        self.public_task = self.create_task("Public", public=True)
        self.other_public_task = self.create_task("Other public", public=True)
        self.private_task = self.create_task("Private")

        self.anonymous = APIClient()
        self.viewer_client = self.login("testuser2")
        self.owner_client = self.login("testuser")

    def create_task(self, name, **kwargs):
        return Task.objects.create(project=self.project, name=name, status=status_codes.COMPLETED,
                                   available_assets=["orthophoto.tif"],
                                   orthophoto_extent=Polygon.from_bbox((57.4, -20.3, 57.5, -20.2)), **kwargs)

    def login(self, username):
        client = APIClient()
        self.assertTrue(client.login(username=username, password="test1234"))
        return client

    def test_jobs_need_change_permission(self):
        for name in ["gaussian_splat", "geometry_correction", "openaerialmap", "cloudimport"]:
            enable_plugin(name)

        task = self.public_task
        requests = [
            ("/api/plugins/gaussian_splat/task/{}/train".format(task.id), {}),
            ("/api/plugins/geometry_correction/task/{}/correct".format(task.id), {}),
            ("/api/plugins/geometry_correction/correct/", {"task_id": str(task.id), "project_id": self.project.id}),
            ("/api/plugins/openaerialmap/task/{}/share".format(task.id), {"oamParams": {"token": "a"}}),
            ("/api/plugins/cloudimport/projects/{}/tasks/{}/import".format(self.project.id, task.id), {}),
        ]

        with mock.patch("coreplugins.gaussian_splat.gaussian_splat.views.TrainView.get_and_check_task", return_value=task), \
                mock.patch("coreplugins.geometry_correction.geometry_correction.views.enqueue_geometry_correction") as correct, \
                mock.patch("coreplugins.openaerialmap.api.upload_orthophoto_to_oam.delay") as share:
            for client in [self.anonymous, self.viewer_client]:
                for url, data in requests:
                    res = client.post(url, data, format="json")
                    self.assertIn(res.status_code, [401, 403, 404], url)
            correct.assert_not_called()
            share.assert_not_called()

            # The owner gets past the access checks
            correct.return_value = mock.Mock(task_id="1", celery_task_id="1")
            for url, data in requests:
                res = self.owner_client.post(url, data, format="json")
                self.assertNotIn(res.status_code, [401, 403, 404], url)
            self.assertEqual(correct.call_count, 2)

        for url in ["/api/plugins/cloudimport/platforms", "/api/plugins/cloudimport/platforms/x/verify"]:
            self.assertIn(self.anonymous.get(url).status_code, [401, 403])

    def test_public_task_does_not_expose_private_tasks(self):
        url = "/api/projects/{}/tasks/{}/monitoring/".format(self.project.id, self.public_task.id)

        def candidates(client):
            res = client.get(url + "candidates")
            self.assertEqual(res.status_code, 200)
            return json.dumps(res.json())

        content = candidates(self.anonymous)
        self.assertIn(str(self.other_public_task.id), content)
        self.assertNotIn(str(self.private_task.id), content)
        self.assertIn(str(self.private_task.id), candidates(self.viewer_client))

        tile = "{}/aligned/tiles/18/1/1"
        compare = {"compare_task": str(self.private_task.id)}
        with mock.patch("app.api.monitoring.render_monitoring_tile", side_effect=RuntimeError("rendered")), \
                mock.patch("app.api.monitoring.ensure_monitoring_products"), \
                mock.patch("app.api.monitoring.monitoring_layer_path", return_value="/x.tif"):
            self.assertEqual(self.anonymous.get(url + tile.format(self.private_task.id) + ".png").status_code, 404)
            with self.assertRaises(RuntimeError):
                self.anonymous.get(url + tile.format(self.other_public_task.id) + ".png")
            with self.assertRaises(RuntimeError):
                self.viewer_client.get(url + tile.format(self.private_task.id) + ".png")

        res = self.anonymous.post(url + "compare", compare, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("could not be found", res.content.decode())

        # Tiles cannot be made arbitrarily large
        with mock.patch("app.api.monitoring.ensure_monitoring_products"), \
                mock.patch("app.api.monitoring.monitoring_layer_path", return_value="/x.tif"):
            res = self.anonymous.get(url + tile.format(self.other_public_task.id) + "@50x.png")
        self.assertEqual(res.status_code, 400)
        self.assertIn("tile size", res.content.decode())

    def test_share_links_are_hidden_from_viewers(self):
        share = ProjectClientShare.objects.create(project=self.project, name="Client", created_by=self.owner,
                                                  role=ProjectClientShare.ROLE_REVIEWER)
        url = "/api/projects/{}/client-shares/".format(self.project.id)

        res = self.viewer_client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)
        self.assertNotIn(str(share.token), res.content.decode())
        self.assertIn(str(share.token), self.owner_client.get(url).content.decode())

        # The portal itself still works without a login
        self.assertEqual(self.anonymous.get("/api/client-shares/{}/".format(share.token)).status_code, 200)

        from app.api.monitoring_runs import ProjectMonitoringRunSerializer
        run = ProjectMonitoringRun(project=self.project, client_share=share)
        serializer = lambda user: ProjectMonitoringRunSerializer(context={"request": mock.Mock(user=user, build_absolute_uri=lambda p: p)})
        self.assertIsNone(serializer(self.viewer).get_portal_url(run))
        self.assertIn(str(share.token), serializer(self.owner).get_portal_url(run))

    def test_portal_does_not_expose_emails(self):
        share = ProjectClientShare.objects.create(project=self.project, name="Client", created_by=self.owner,
                                                  role=ProjectClientShare.ROLE_REVIEWER)
        url = "/api/client-shares/{}/".format(share.token)
        res = self.anonymous.post(url + "comments/", {"author_name": "Ann", "author_email": "ann@example.com", "body": "Hi"}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(share.comments.get().author_email, "ann@example.com")
        content = self.anonymous.get(url).content.decode()
        self.assertIn("Ann", content)
        self.assertNotIn("ann@example.com", content)

    def test_folder_intake_needs_superuser_without_root(self):
        self.viewer.is_staff = True
        self.viewer.save()
        assign_perm("change_project", self.viewer, self.project)
        data = {"project": self.project.id, "folder": "/tmp", "min_age": "0", "dry_run": "on"}
        with mock.patch("app.views.app.intake_onedrive_folder", return_value=[]) as intake, \
                mock.patch.dict(os.environ, {"WO_ONEDRIVE_INTAKE_DIR": ""}):
            self.viewer_client.post("/operations/", data)
            intake.assert_not_called()
            os.environ["WO_ONEDRIVE_INTAKE_DIR"] = "/tmp"
            self.assertContains(self.viewer_client.post("/operations/", data), "OneDrive intake complete")
            intake.assert_called_once()

    def test_mission_planner(self):
        enable_plugin("mission_planner")
        url = "/api/plugins/mission_planner/project/{}/missions".format(self.project.id)
        data = {"name": "", "capture_date": "2026-12-31", "geometry": json.dumps({"type": "Point", "coordinates": [57.5, -20.2]})}

        self.assertIn(self.anonymous.get(url).status_code, [401, 403])
        self.assertEqual(self.viewer_client.get(url).json()["missions"], [])
        self.assertEqual(self.viewer_client.post(url, data).status_code, 404)

        self.assertEqual(self.owner_client.post(url, {"name": "No geometry"}).status_code, 400)
        res = self.owner_client.post(url, data)
        self.assertEqual(res.status_code, 201)
        mission_url = "{}/{}".format(url, res.json()["mission"]["id"])
        self.assertEqual(self.viewer_client.delete(mission_url).status_code, 404)
        self.assertEqual(self.owner_client.patch(mission_url, {"name": "Flight 2"}).status_code, 200)
        self.assertEqual(self.viewer_client.get(url).json()["missions"][0]["name"], "Flight 2")
        self.assertEqual(self.owner_client.delete(mission_url).status_code, 204)
        self.assertEqual(self.viewer_client.get(url).json()["missions"], [])

    def test_project_files(self):
        geojson = b'{"type":"FeatureCollection","features":[]}'
        photo = b"photo bytes"
        base = "/api/projects/{}/".format(self.project.id)
        overlay = self.owner_client.post(base + "design-overlays/", {"file": SimpleUploadedFile("plan.geojson", geojson)}).json()
        field_photo = self.owner_client.post(base + "field-photos/", {
            "image": SimpleUploadedFile("gate.jpg", photo),
            "location": json.dumps({"type": "Point", "coordinates": [57.5, -20.2]})}).json()

        for url, content, disposition in [(overlay["file_url"], geojson, "attachment"), (field_photo["image_url"], photo, "inline")]:
            for client in [self.owner_client, self.viewer_client]:
                res = client.get(url)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(b"".join(res.streaming_content), content)
                self.assertTrue(res["Content-Disposition"].startswith(disposition))
            self.assertIn(self.anonymous.get(url).status_code, [401, 403, 404])

        # Files that the map cannot show
        for name, content in [("a.geojson", b"{"), ("a.geojson", b"[]"), ("a.json", b"{}"), ("a.zip", b"no zip")]:
            res = self.owner_client.post(base + "design-overlays/", {"file": SimpleUploadedFile(name, content)})
            self.assertEqual(res.status_code, 400, content)
            self.assertIn("file", res.json())

    def test_monitoring_bounds_are_geographic(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.tif")
            with rasterio.open(path, "w", driver="GTiff", width=100, height=100, count=1, dtype="uint8", crs="EPSG:32740",
                               transform=from_origin(550000, 7760000, 1, 1)) as f:
                bounds = list(f.bounds)
            west, south, east, north = map_bounds({"absolute_path": path, "bounds": bounds})
        self.assertTrue(57 < west < east < 58)
        self.assertTrue(-21 < south < north < -20)

    def test_plugin_files_follow_updates(self):
        plugin = get_plugin_by_name("measure")
        url = plugin.get_include_js_urls()[0]
        self.assertRegex(url, r"^/plugins/measure/main\.js\?v=[0-9a-f]{12}$")

        res = self.owner_client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Cache-Control"], "no-cache")
        self.assertIn(b"measure/build/app.js", b"".join(res.streaming_content))

    def test_orthophotos_without_alpha(self):
        task = Task.objects.create(project=self.project, name="rgbn", status=status_codes.COMPLETED, available_assets=["orthophoto.tif"])
        path = task.get_asset_download_path("orthophoto.tif")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = np.full((64, 64), 120, dtype="uint8")
        data[:20] = 0 # no data: the tiles get a mask
        with rasterio.open(path, "w", driver="GTiff", width=64, height=64, count=4, dtype="uint8", crs="EPSG:4326",
                           transform=from_origin(57.5, -20.2, 0.00001, 0.00001), nodata=0) as f:
            for band in range(1, 5):
                f.write(data, band)
            f.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.gray)
            f.set_band_description(4, "nir")
        task.update_orthophoto_bands_field(commit=True)
        self.assertEqual(len(task.orthophoto_bands), 4)

        base = "/api/projects/{}/tasks/{}/orthophoto/".format(self.project.id, task.id)
        tile = morecantile.tms.get("WebMercatorQuad").tile(57.5003, -20.2003, 20)
        for query in ["", "?formula=VARI&bands=auto&color_map=rdylgn", "?formula=NDVI&bands=auto&color_map=rdylgn"]:
            self.assertEqual(self.owner_client.get(base + "metadata" + query).status_code, 200, query)
            res = self.owner_client.get(base + "tiles/{}/{}/{}".format(tile.z, tile.x, tile.y) + (query + "&rescale=-1,1" if query else ""))
            self.assertEqual(res.status_code, 200, query)
