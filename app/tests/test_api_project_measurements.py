import json
import os
import tempfile

import numpy as np
import rasterio
from django.contrib.auth.models import User
from django.test import Client
from guardian.shortcuts import assign_perm
from rasterio.transform import from_origin

from app.models import Project, ProjectMeasurement, Task
from app.services.monitoring.overlays import build_terrain_delta_overlay
from coreplugins.measure.volume import calc_volume
from nodeodm import status_codes

from .classes import BootTestCase

POLYGON = {
    'type': 'Polygon',
    'coordinates': [[[57.5, -20.2], [57.501, -20.2], [57.501, -20.201], [57.5, -20.201], [57.5, -20.2]]],
}


def write_dem(path, data, origin=(500000, 1000)):
    with rasterio.open(
        path, 'w', driver='GTiff', height=data.shape[0], width=data.shape[1], count=1,
        dtype='float32', crs='EPSG:32740', transform=from_origin(origin[0], origin[1], 1, 1), nodata=-9999,
    ) as dst:
        dst.write(data.astype('float32'), 1)


class TestProjectMeasurementsApi(BootTestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.get(username='testuser')
        self.other_user = User.objects.get(username='testuser2')
        self.project = Project.objects.get(owner=self.user)
        self.other_project = Project.objects.get(owner=self.other_user)
        for perm in ['view_project', 'add_project', 'change_project', 'delete_project']:
            assign_perm(perm, self.user, self.project)
        self.client.login(username='testuser', password='test1234')
        self.task = Task.objects.create(project=self.project, name='Flight', status=status_codes.COMPLETED)
        self.other_task = Task.objects.create(project=self.other_project, name='Other', status=status_codes.COMPLETED)

    def url(self, measurement_id=None, project=None):
        base = f'/api/projects/{(project or self.project).id}/measurements/'
        return base if measurement_id is None else f'{base}{measurement_id}/'

    def create(self, **overrides):
        data = {
            'task': str(self.task.id),
            'name': 'North stockpile',
            'geometry': POLYGON,
            'length_m': 430.5,
            'area_m2': 11500.25,
            'cut_m3': 10,
            'fill_m3': 4,
            'net_m3': 999,
            'base_method': 'triangulate',
            'density_t_m3': 1.6,
            'tonnage_t': 999,
        }
        data.update(overrides)
        return self.client.post(self.url(), json.dumps(data), content_type='application/json')

    def test_create_list_update_and_delete(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.content)
        created = response.json()
        self.assertEqual(created['measurement_type'], 'polygon')
        self.assertEqual(created['created_by'], 'testuser')
        self.assertEqual(created['task_name'], 'Flight')
        # Derived values come from the server, not from the request
        self.assertAlmostEqual(created['net_m3'], 6)
        self.assertAlmostEqual(created['tonnage_t'], 16)

        listing = self.client.get(self.url())
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([m['id'] for m in listing.json()], [created['id']])
        self.assertEqual(len(self.client.get(self.url() + f'?task={self.other_task.id}').json()), 0)

        response = self.client.patch(
            self.url(created['id']),
            json.dumps({'name': 'North stockpile (gravel)', 'density_t_m3': 2}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['name'], 'North stockpile (gravel)')
        self.assertAlmostEqual(response.json()['tonnage_t'], 20)

        self.assertEqual(self.client.delete(self.url(created['id'])).status_code, 204)
        self.assertEqual(ProjectMeasurement.objects.count(), 0)

    def test_line_and_point_measurements(self):
        response = self.create(
            geometry={'type': 'LineString', 'coordinates': [[57.5, -20.2], [57.501, -20.2]]},
            area_m2=None, cut_m3=None, fill_m3=None, net_m3=None, density_t_m3=None,
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['measurement_type'], 'line')
        self.assertIsNone(response.json()['tonnage_t'])

        response = self.create(geometry={'type': 'Point', 'coordinates': [57.5, -20.2]}, length_m=None,
                               area_m2=None, cut_m3=None, fill_m3=None, density_t_m3=None)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['measurement_type'], 'point')

    def test_invalid_values_are_refused(self):
        self.assertEqual(self.create(geometry={'type': 'MultiPolygon', 'coordinates': []}).status_code, 400)
        self.assertEqual(self.create(geometry='nope').status_code, 400)
        self.assertEqual(self.create(cut_m3=-1).status_code, 400)
        self.assertEqual(self.create(density_t_m3=-2).status_code, 400)
        self.assertEqual(self.create(task=str(self.other_task.id)).status_code, 400)
        self.assertEqual(self.create(name='').status_code, 400)
        self.assertEqual(ProjectMeasurement.objects.count(), 0)

    def test_permissions(self):
        created = self.create().json()

        # Another user cannot see or change them
        other = Client()
        other.login(username='testuser2', password='test1234')
        self.assertEqual(other.get(self.url()).status_code, 404)
        self.assertEqual(other.delete(self.url(created['id'])).status_code, 404)

        # A viewer can read, not write
        assign_perm('view_project', self.other_user, self.project)
        self.assertEqual(len(other.get(self.url()).json()), 1)
        response = other.post(self.url(), json.dumps({'name': 'x', 'geometry': POLYGON}), content_type='application/json')
        self.assertIn(response.status_code, (403, 404))
        self.assertIn(other.delete(self.url(created['id'])).status_code, (403, 404))

        # A measurement of this project is not reachable through another project
        self.assertEqual(other.get(self.url(created['id'], project=self.other_project)).status_code, 404)

        # Visitors cannot write, even when the project is open for editing
        self.project.public = True
        self.project.public_edit = True
        self.project.save()
        anonymous = Client()
        response = anonymous.post(self.url(), json.dumps({'name': 'x', 'geometry': POLYGON}), content_type='application/json')
        # Refused like every change of a project that the visitor may not make
        self.assertIn(response.status_code, (401, 403, 404))
        self.assertEqual(ProjectMeasurement.objects.count(), 1)


class TestVolumeNumbers(BootTestCase):
    def test_cut_and_fill_are_not_netted(self):
        with tempfile.TemporaryDirectory() as tmp:
            dem = os.path.join(tmp, 'dsm.tif')
            data = np.full((40, 40), 100.0)
            data[10:20, 10:20] = 101.0   # heap: 100 cells, 1 m high
            data[22:30, 22:27] = 99.0    # hollow: 40 cells, 1 m deep
            write_dem(dem, data)

            # Corners on flat ground, in the CRS of the DEM
            pts = [(500005.5, 994.5), (500034.5, 994.5), (500034.5, 965.5), (500005.5, 965.5)]
            from osgeo import osr
            src = osr.SpatialReference()
            src.ImportFromEPSG(32740)
            dst = osr.SpatialReference()
            dst.ImportFromEPSG(4326)
            transform = osr.CoordinateTransformation(src, dst)
            lonlat = []
            for x, y in pts:
                lat, lon = transform.TransformPoint(x, y)[:2]
                lonlat.append([lon, lat])

            result = calc_volume(dem, pts=lonlat, pts_epsg=4326, base_method='average')
            self.assertNotIn('error', result, result)
            output = result['output']
            self.assertAlmostEqual(output['cut'], 100, delta=0.5)
            self.assertAlmostEqual(output['fill'], 40, delta=0.5)
            self.assertAlmostEqual(output['net'], 60, delta=0.5)
            self.assertAlmostEqual(output['volume'], 60, delta=0.5)
            self.assertEqual(output['base_method'], 'average')

    def test_noise_limit_in_terrain_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            reference = os.path.join(tmp, 'reference.tif')
            compare = os.path.join(tmp, 'compare.tif')
            before = np.full((64, 64), 50.0)
            after = before + 0.02            # survey noise everywhere
            after[0:10, 0:10] += 1.0         # real fill: 100 cells
            after[20:30, 20:25] -= 2.0       # real cut: 50 cells
            write_dem(reference, after)
            write_dem(compare, before)
            alignment = {'shift_units': {'x': 0.0, 'y': 0.0}}

            result = build_terrain_delta_overlay(reference, compare, dict(alignment), os.path.join(tmp, 'a.tif'), noise_threshold=0.05)
            stats = result['stats']
            self.assertEqual(stats['noise_threshold'], 0.05)
            self.assertAlmostEqual(stats['positive_volume'], 102, delta=0.01)
            self.assertAlmostEqual(stats['negative_volume'], -99, delta=0.01)
            self.assertAlmostEqual(stats['net_volume'], 3, delta=0.01)
            self.assertAlmostEqual(stats['changed_area'], 150, delta=0.01)
            self.assertAlmostEqual(stats['compared_area'], 4096, delta=0.01)
            # Without the limit, the noise of the unchanged ground is counted as fill
            self.assertAlmostEqual(stats['raw_positive_volume'], 102 + 0.02 * (4096 - 150), delta=0.05)

            unfiltered = build_terrain_delta_overlay(reference, compare, dict(alignment), os.path.join(tmp, 'b.tif'), noise_threshold=0)
            self.assertAlmostEqual(unfiltered['stats']['positive_volume'], unfiltered['stats']['raw_positive_volume'], delta=0.001)

    def test_noise_limit_setting(self):
        from app.services.monitoring.common import TERRAIN_NOISE_THRESHOLD, terrain_noise_threshold

        previous = os.environ.pop('WO_MONITORING_NOISE_THRESHOLD', None)
        try:
            self.assertEqual(terrain_noise_threshold(), TERRAIN_NOISE_THRESHOLD)
            os.environ['WO_MONITORING_NOISE_THRESHOLD'] = '0.12'
            self.assertEqual(terrain_noise_threshold(), 0.12)
            for bad in ('-1', 'abc', 'nan'):
                os.environ['WO_MONITORING_NOISE_THRESHOLD'] = bad
                self.assertEqual(terrain_noise_threshold(), TERRAIN_NOISE_THRESHOLD)
        finally:
            os.environ.pop('WO_MONITORING_NOISE_THRESHOLD', None)
            if previous is not None:
                os.environ['WO_MONITORING_NOISE_THRESHOLD'] = previous
