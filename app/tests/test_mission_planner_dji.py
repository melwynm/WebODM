import io
import math
import zipfile
from xml.etree import ElementTree

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework import status
from rest_framework.test import APIClient
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from app.models import Project
from app.tests.classes import BootTestCase
from coreplugins.mission_planner import dji

KML = '{http://www.opengis.net/kml/2.2}'
LON, LAT = 57.5, -20.25
KX, KY = 111412.84 * math.cos(math.radians(LAT)) - 93.5 * math.cos(3 * math.radians(LAT)), 110700.0


def ring(*metres):
    points = [[LON + x / KX, LAT + y / KY] for x, y in metres]
    return points + [points[0]]


def metres(point):
    return (point[0] - LON) * KX, (point[1] - LAT) * KY


def collection(*geometries):
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {}, 'geometry': g} for g in geometries]}


def polygon(*points):
    return {'type': 'Polygon', 'coordinates': [ring(*points)]}


SQUARE = polygon((0, 0), (300, 0), (300, 200), (0, 200))
L_SHAPE = polygon((0, 0), (400, 0), (400, 120), (130, 120), (130, 350), (0, 350))


def plan(shape=SQUARE, **settings):
    return dji.build_plan(shape if shape['type'] == 'FeatureCollection' else collection(shape), dji.read_settings(settings))


def read_kmz(content):
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        assert sorted(z.namelist()) == ['wpmz/template.kml', 'wpmz/waylines.wpml']
        return [ElementTree.fromstring(z.read('wpmz/' + n)) for n in ('template.kml', 'waylines.wpml')]


def values(root, tag):
    return [e.text for e in root.iter() if e.tag.endswith('}' + tag)]


class TestDJIFlightPlan(SimpleTestCase):
    def assertCovered(self, shape, result):
        """ Every part of the area lies between photos with at least the overlap that was asked """
        area = Polygon([metres(p) for p in shape['coordinates'][0]])
        half = result['line_spacing'] / 2 + 0.3
        lines = []
        for flight in result['flights']:
            for first, last, _spacing in flight['runs']:
                lines.append(LineString([metres(p) for p in flight['points'][first:last + 1]]).buffer(half, cap_style=2))
        self.assertLess(area.difference(unary_union(lines)).area, 1)

    def test_lines_cover_the_whole_area(self):
        for shape in (SQUARE, L_SHAPE, polygon((0, 0), (250, 60), (180, 300), (-40, 190))):
            for direction in ('', 0, 30, 90, 135):
                with self.subTest(direction=direction):
                    self.assertCovered(shape, plan(shape, direction=direction))

    def test_direction_is_a_compass_direction(self):
        for direction, along in ((0, 1), (90, 0)):
            a, b = [metres(p) for p in plan(direction=direction)['flights'][0]['points'][:2]]
            self.assertAlmostEqual(a[1 - along], b[1 - along], delta=0.5)
        # 45 degrees is north-east
        a, b = [metres(p) for p in plan(direction=45)['flights'][0]['points'][:2]]
        self.assertAlmostEqual(b[0] - a[0], b[1] - a[1], delta=1)
        # Automatic follows the long side
        self.assertEqual(plan()['direction'], 90)

    def test_way_between_lines_is_short(self):
        for shape in (SQUARE, L_SHAPE):
            for direction in (0, 90):
                result = plan(shape, direction=direction)
                points = [metres(p) for p in result['flights'][0]['points']]
                for a, b in zip(points[1::2], points[2::2]):
                    # The step in the L is the only longer one
                    self.assertLess(math.dist(a, b), 300)
                # Otherwise the lines are flown back and forth
                steps = [math.dist(a, b) for a, b in zip(points[1::2], points[2::2])]
                self.assertLessEqual(sum(s > result['line_spacing'] + 1 for s in steps), 1)

    def test_numbers(self):
        result = plan(height=100)
        # DJI gives height / 36.5 for this camera
        self.assertAlmostEqual(result['gsd'], 100 / 36.5, delta=0.1)
        self.assertAlmostEqual(result['area'], 60000, delta=300)
        # 300 m lines with a photo more at each end
        self.assertEqual(result['lines'], math.ceil(200 / result['line_spacing']) + 1)
        denser = plan(height=100, front_overlap=90)
        self.assertGreater(denser['photos'], result['photos'] * 1.8)

    def test_speed_follows_the_camera(self):
        result = plan(drone='m3t', height=30, front_overlap=90, speed=15)
        self.assertLessEqual(result['speed'] * 2, result['photo_spacing'])
        self.assertTrue(any('Speed lowered' in w for w in result['warnings']))

    def test_pilot_file(self):
        result = plan(L_SHAPE, drone='m3e', height=60)
        name, content = dji.build_file('Site A / north', result)
        self.assertEqual(name, 'Site_A_north.kmz')
        template, waylines = read_kmz(content)
        flight = result['flights'][0]

        for root in (template, waylines):
            self.assertEqual(values(root, 'droneEnumValue'), ['77'])
            self.assertEqual(values(root, 'payloadEnumValue'), ['66'])
            self.assertEqual(values(root, 'index'), [str(i) for i in range(len(flight['points']))])
            self.assertEqual(values(root, 'actionGroupId'), [str(i) for i in range(len(flight['runs']) + 1)])
            self.assertEqual(set(values(root, 'gimbalPitchRotateAngle')), {'-90'})
            self.assertEqual(set(values(root, 'actionTriggerParam')), {'%.1f' % result['photo_spacing']})
            self.assertEqual(set(values(root, 'actionGroupMode')), {'sequence'})
        # Same actions in both files: DJI Pilot 2 writes the second again from the first
        self.assertEqual(values(template, 'actionGroupStartIndex'), values(waylines, 'actionGroupStartIndex'))
        self.assertEqual(set(values(waylines, 'executeHeight')), {'60'})
        self.assertEqual(values(waylines, 'executeHeightMode'), ['relativeToStartPoint'])
        self.assertEqual(values(waylines, 'globalRTHHeight'), ['100'])
        lon, lat = [float(v) for v in waylines.find('.//' + KML + 'coordinates').text.split(',')]
        self.assertAlmostEqual(lon, flight['points'][0][0], places=8)
        self.assertAlmostEqual(lat, flight['points'][0][1], places=8)

    def test_lens_is_named_for_drones_with_several(self):
        template, waylines = read_kmz(dji.build_file('a', plan(drone='m30t'))[1])
        self.assertEqual(values(template, 'imageFormat'), ['wide'])
        self.assertEqual(set(values(waylines, 'payloadLensIndex')), {'wide'})

    def test_fly_files(self):
        result = plan(drone='mini4pro', height=50)
        self.assertGreater(len(result['flights']), 1)
        name, content = dji.build_file('House', result)
        self.assertEqual(name, 'House_flights.zip')
        photos = 0
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            self.assertEqual(len(z.namelist()), len(result['flights']))
            for file_name in z.namelist():
                template, waylines = read_kmz(z.read(file_name))
                self.assertEqual(values(waylines, 'droneEnumValue'), ['68'])
                self.assertEqual(values(waylines, 'payloadInfo'), [])
                points = len(values(waylines, 'index'))
                self.assertTrue(2 <= points <= 200)
                # A photo at every point
                self.assertEqual(values(waylines, 'actionActuatorFunc').count('takePhoto'), points)
                self.assertNotIn('multipleDistance', values(waylines, 'actionTriggerType'))
                ids = values(waylines, 'actionId')
                self.assertEqual(len(ids), len(set(ids)))
                photos += points
        self.assertEqual(photos, result['photos'])

    def test_fly_flights_keep_to_one_battery(self):
        for drone in ('mini4pro', 'air3'):
            for flight in plan(drone=drone, height=40, speed=3)['flights']:
                self.assertLessEqual(flight['seconds'], dji.DRONES[drone]['minutes'] * 60 + 30)
                self.assertGreaterEqual(len(flight['points']), 2)

    def test_line(self):
        line = {'type': 'LineString', 'coordinates': ring((0, 0), (200, 0), (200, 150))[:-1]}
        result = plan(line)
        self.assertEqual(len(result['flights'][0]['points']), 3)
        self.assertEqual(result['flights'][0]['runs'], [(0, 2, result['photo_spacing'])])
        fly = plan(line, drone='air3')
        self.assertGreater(fly['photos'], 15)

    def test_several_areas_and_ignored_shapes(self):
        far = polygon((600, 0), (700, 0), (700, 100), (600, 100))
        result = plan(collection(SQUARE, far, {'type': 'Point', 'coordinates': [LON, LAT]}))
        self.assertAlmostEqual(result['area'], 70000, delta=400)
        self.assertTrue(any('Points' in w for w in result['warnings']))
        both = {'type': 'MultiPolygon', 'coordinates': [SQUARE['coordinates'], far['coordinates']]}
        self.assertEqual(plan(both)['photos'], result['photos'])

    def test_refused_plans(self):
        for shape in (
            {'type': 'Point', 'coordinates': [LON, LAT]},
            {'type': 'Polygon', 'coordinates': [[[550000, 7760000], [550300, 7760000], [550300, 7760200], [550000, 7760000]]]},
            polygon((0, 0), (100, 100), (100, 0), (0, 100)),
            polygon((0, 0), (20000, 0), (20000, 20000)),
            polygon((0, 0), (0, 0), (0, 0)),
            {'type': 'Polygon', 'coordinates': 'x'},
            {'type': 'Polygon', 'coordinates': []},
            {'type': 'LineString', 'coordinates': [[None, None], [1, 2]]},
        ):
            with self.subTest(shape=str(shape)[:80]), self.assertRaises(dji.FlightPlanError):
                plan(shape)
        with self.assertRaises(dji.FlightPlanError):
            plan(polygon((0, 0), (5000, 0), (5000, 5000), (0, 5000)), height=30, front_overlap=90)

    def test_refused_settings(self):
        for settings in ({'drone': 'x'}, {'height': 'abc'}, {'height': 'nan'}, {'height': 5}, {'side_overlap': 100},
                         {'speed': 0}, {'direction': 'north'}):
            with self.subTest(settings=settings), self.assertRaises(dji.FlightPlanError):
                dji.read_settings(settings)


class TestDJIFlightAPI(BootTestCase):
    def test_summary_download_and_permissions(self):
        client = APIClient()
        client.login(username='testuser', password='test1234')
        project = Project.objects.create(owner=User.objects.get(username='testuser'), name='flight')
        base = '/api/plugins/mission_planner/project/{}/missions'.format(project.id)
        res = client.post(base, {'name': 'Été <1>', 'geometry': collection(SQUARE)}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        url = '{}/{}/dji'.format(base, res.data['mission']['id'])

        res = client.get(url, {'drone': 'm3e', 'height': '70', 'direction': ''})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['height'], 70)
        self.assertEqual(len(res.data['paths']), 1)
        self.assertNotIn('flights', res.data)

        res = client.get(url + '/download', {'drone': 'm3e'})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn('.kmz', res['Content-Disposition'])
        read_kmz(res.content)

        res = client.get(url, {'height': '9999'})
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Height', res.data['error'])
        self.assertEqual(client.get(base + '/nope/dji').status_code, status.HTTP_404_NOT_FOUND)

        other = APIClient()
        self.assertIn(other.get(url).status_code, (401, 403))
        other.login(username='testuser2', password='test1234')
        for address in (url, url + '/download'):
            self.assertEqual(other.get(address).status_code, status.HTTP_404_NOT_FOUND)
