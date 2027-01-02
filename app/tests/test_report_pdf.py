import json
import os
from unittest.mock import patch

import numpy as np
import rasterio
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from guardian.shortcuts import assign_perm
from rasterio.transform import from_origin
from rasterio.warp import transform

from app.models import Project, ProjectIssue, ProjectMeasurement, ProjectMonitoringRun, Setting, Task
from app.services.project_reports import build_project_progress_report
from app.services.report_maps import render_map
from app.services.report_pdf import Brand, Mark, MapFigure, ReportPdf, render_progress_report_pdf
from nodeodm import status_codes

from .classes import BootTestCase

LEFT, TOP, SIZE = 558000, 7739000, 200


def lonlat(x, y):
    lons, lats = transform('EPSG:32740', 'EPSG:4326', [x], [y])
    return [lons[0], lats[0]]


def square(x, y, side):
    return {'type': 'Polygon', 'coordinates': [[
        lonlat(x, y), lonlat(x + side, y), lonlat(x + side, y + side), lonlat(x, y + side), lonlat(x, y)]]}


class TestReportPdf(BootTestCase):
    def setUp(self):
        self.client = Client()
        self.client.login(username='testuser', password='test1234')
        self.user = User.objects.get(username='testuser')
        self.project = Project.objects.get(owner=self.user)
        self.other_project = Project.objects.get(owner=User.objects.get(username='testuser2'))
        assign_perm('view_project', self.user, self.project)
        self.task = self.create_task('Survey & one', ['orthophoto.tif', 'dsm.tif'])
        self.url = '/api/projects/{}/reports/progress'.format(self.project.id)

    def create_task(self, name, assets):
        task = Task.objects.create(project=self.project, name=name, status=status_codes.COMPLETED,
                                   available_assets=assets, created_at=timezone.now(), epsg=32740)
        rows, cols = np.indices((SIZE, SIZE))
        for asset in assets:
            path = task.get_asset_download_path(asset)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            color = asset == 'orthophoto.tif'
            with rasterio.open(path, 'w', driver='GTiff', width=SIZE, height=SIZE, count=3 if color else 1,
                               dtype='uint8' if color else 'float32', crs='EPSG:32740',
                               transform=from_origin(LEFT, TOP, 1, 1), nodata=None if color else -9999) as dst:
                if color:
                    dst.write(np.stack([rows % 200 + 20, cols % 200 + 20, rows * 0 + 90]).astype('uint8'))
                else:
                    dst.write((50 + rows / 10).astype('float32'), 1)
        return task

    def measure(self, **kwargs):
        values = dict(project=self.project, task=self.task, name='Stockpile', created_by=self.user,
                      geometry=square(LEFT + 50, TOP - 100, 40), area_m2=1600, cut_m3=120.5, fill_m3=20.5,
                      net_m3=100, base_method='triangulate')
        values.update(kwargs)
        return ProjectMeasurement.objects.create(**values)

    def sections(self, **kwargs):
        """All the texts of the report"""
        pdf = ReportPdf(self.project, build_project_progress_report(self.project), **kwargs)
        texts = []

        def collect(item):
            if hasattr(item, 'text'):
                texts.append(item.text)
            for child in getattr(item, '_content', []):
                collect(child)
            for row in getattr(item, '_cellvalues', []):
                for cell in row:
                    for child in cell if isinstance(cell, (list, tuple)) else [cell]:
                        collect(child)

        for section in (pdf._summary, pdf._volumes, pdf._changes, pdf._issues, pdf._surveys):
            for item in section():
                collect(item)
        return '\n'.join(texts)

    def test_pdf_with_maps_volumes_and_issues(self):
        self.measure(density_t_m3=1.6, tonnage_t=192.8)
        self.measure(name='Road', geometry={'type': 'LineString', 'coordinates': [
            lonlat(LEFT + 10, TOP - 10), lonlat(LEFT + 90, TOP - 10)]}, length_m=80, area_m2=None,
            cut_m3=None, fill_m3=None, net_m3=None, base_method='')
        ProjectIssue.objects.create(project=self.project, task=self.task, title='Crack <img src="file:///etc/passwd"/> & <b>',
                                    description='First\nsecond \x07 line', created_by=self.user,
                                    geometry={'type': 'Point', 'coordinates': lonlat(LEFT + 20, TOP - 20)})

        response = self.client.get(self.url + '?format=pdf&client=Roads %26 Co')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('-report.pdf', response['Content-Disposition'])
        self.assertTrue(response.content.startswith(b'%PDF'))

        text = self.sections()
        for expected in ('120.5 m³', '20.5 m³', '100.0 m³', '192.8 t', '1.6 t/m³', 'Length 80.0 m',
                         'Surface between the edge points: M1', 'Survey &amp; one',
                         'Crack &lt;img src="file:///etc/passwd"/&gt; &amp; &lt;b&gt;'):
            self.assertIn(expected, text)

    def test_pdf_permissions_are_project_scoped(self):
        response = self.client.get('/api/projects/{}/reports/progress?format=pdf'.format(self.other_project.id))
        self.assertEqual(response.status_code, 404)

    def test_pdf_without_surveys_and_with_damaged_files(self):
        with open(self.task.get_asset_download_path('orthophoto.tif'), 'wb') as f:
            f.write(b'not an image')
        self.measure()
        self.assertEqual(self.client.get(self.url + '?format=pdf').status_code, 200)

        Task.objects.filter(project=self.project).delete()
        self.assertEqual(self.client.get(self.url + '?format=pdf').status_code, 200)

    def test_all_open_issues_and_long_texts_are_in_the_report(self):
        for i in range(15):
            ProjectIssue.objects.create(project=self.project, title='Issue {}'.format(i), created_by=self.user,
                                        description='word ' * 2000 if i == 3 else '', priority='critical' if i == 9 else 'low')
        report = build_project_progress_report(self.project)
        self.assertEqual(len(report['open_issues']), 15)
        self.assertEqual(ReportPdf(self.project, report).issues[0]['title'], 'Issue 9')
        self.assertTrue(render_progress_report_pdf(self.project, report).startswith(b'%PDF'))

    def test_only_published_comparisons_are_used(self):
        baseline = self.create_task('Baseline', ['orthophoto.tif', 'dsm.tif'])
        run = ProjectMonitoringRun.objects.create(project=self.project, current_task=self.task, baseline_task=baseline,
                                                  status=ProjectMonitoringRun.STATUS_REVIEW, created_by=self.user)
        self.assertIsNone(build_project_progress_report(self.project)['monitoring_run'])

        run.status = ProjectMonitoringRun.STATUS_PUBLISHED
        run.published_at = timezone.now()
        run.save()
        self.assertEqual(build_project_progress_report(self.project)['monitoring_run']['id'], str(run.id))
        self.assertIn('No volume is given for this comparison', self.sections())

        metadata = {'terrain_deltas': {'dsm': {
            'absolute_path': self.task.get_asset_download_path('dsm.tif'),
            'stats': {'positive_volume': 30.0, 'negative_volume': -12.5, 'net_volume': 17.5, 'noise_threshold': 0.05,
                      'changed_area': 400.0, 'compared_area': 900.0}}}}
        ready = {'cache': {'ready': True}, 'terrain_products': {}}
        with patch('app.services.project_reports.monitoring_pair_readiness', return_value=ready), \
                patch('app.services.project_reports.ensure_monitoring_products', return_value=metadata), \
                patch('app.services.project_reports.render_layer_payload', return_value={'alignment': None}):
            text = self.sections()
        for expected in ('30.0 m³', '12.5 m³', '17.5 m³', '5 cm or less'):
            self.assertIn(expected, text)

    def test_report_saved_before_this_version(self):
        report = build_project_progress_report(self.project)
        for key in ('surveys', 'measurements', 'field_photos'):
            del report[key]
        self.assertTrue(render_progress_report_pdf(self.project, report).startswith(b'%PDF'))

    def test_survey_accuracy_and_capture_date(self):
        folder = self.task.assets_path('odm_report')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'stats.json'), 'w') as f:
            json.dump({
                'odm_processing_statistics': {'average_gsd': 2.5},
                'processing_statistics': {'area': 25000, 'start_date': '05/12/2026 at 09:00:00'},
                'checkpoints': {'rmse': {'x': 0.03, 'y': 0.04, 'z': 0.06}},
            }, f)
        text = self.sections()
        for expected in ('5.0 cm horizontal, 6.0 cm vertical', 'error at checkpoints', 'Flown 5 December 2026', '2.50 ha'):
            self.assertIn(expected, text)

    def test_map_position_and_crop(self):
        path = self.task.get_asset_download_path('orthophoto.tif')
        report_map = render_map(path, long_side=100)
        self.assertEqual((report_map.width, report_map.height), (100, 100))
        self.assertAlmostEqual(report_map.width_meters(), 200, places=3)
        (x, y), = report_map.fractions([lonlat(LEFT + 50, TOP - 150)])
        self.assertAlmostEqual(x, 0.25, places=3)
        self.assertAlmostEqual(y, 0.75, places=3)

        cropped = render_map(path, crop=square(LEFT + 50, TOP - 100, 40))
        self.assertLess(cropped.width, 50)
        (x, y), = cropped.fractions([lonlat(LEFT + 70, TOP - 80)])
        self.assertAlmostEqual(x, 0.5, delta=0.05)
        self.assertAlmostEqual(y, 0.5, delta=0.05)
        self.assertIsNone(render_map(path, crop=square(LEFT + 5000, TOP, 40)))

        outside = Mark('1', {'type': 'Point', 'coordinates': lonlat(LEFT + 900, TOP)}, None)
        inside = Mark('2', square(LEFT + 50, TOP - 100, 40), None)
        self.assertEqual([mark.label for mark, _ in MapFigure(report_map, [outside, inside]).placed], ['2'])

    def test_brand_color_is_readable(self):
        theme = Setting.objects.get().theme
        theme.header_background, theme.button_primary = '#ffff00', '#123456'
        self.assertEqual(Brand._color(theme).hexval(), '0x123456')
        theme.header_background = '#7a1020'
        self.assertEqual(Brand._color(theme).hexval(), '0x7a1020')
