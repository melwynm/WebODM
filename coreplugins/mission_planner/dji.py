"""
Turns the area or line of a mission plan into a flight that DJI apps can open.

DJI apps read a KMZ file holding wpmz/template.kml (what the app shows and edits)
and wpmz/waylines.wpml (what the drone flies). The format is described in
https://github.com/dji-sdk/Cloud-API-Doc (docs/en/60.api-reference/00.dji-wpml).

Two apps are supported, and they need different files:
 - DJI Pilot 2 (enterprise drones) takes photos at a fixed distance along each line.
 - DJI Fly (consumer drones) ignores distance triggers and refuses more than 200
   points, so each photo is a point where the drone stops, split over several files.
"""
import io
import math
import re
import time
import zipfile
from xml.sax.saxutils import escape

from django.utils.translation import gettext as _
from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

PILOT = 'pilot'
FLY = 'fly'

# focal: 35 mm equivalent of the wide camera. width/height: pixels of the default photo size.
# interval: shortest time between two photos, in seconds. minutes: cautious time on one battery.
DRONES = {
    'm3e': {'name': 'Mavic 3 Enterprise', 'app': PILOT, 'drone': (77, 0), 'payload': 66, 'lens': None,
            'focal': 24, 'width': 5280, 'height': 3956, 'interval': 0.7, 'minutes': 30},
    'm3t': {'name': 'Mavic 3 Thermal', 'app': PILOT, 'drone': (77, 1), 'payload': 67, 'lens': 'wide',
            'focal': 24, 'width': 4000, 'height': 3000, 'interval': 2, 'minutes': 30},
    'm3m': {'name': 'Mavic 3 Multispectral', 'app': PILOT, 'drone': (77, 2), 'payload': 68,
            # DJI's own files spell it "visable". The multispectral cameras see a little less than the RGB one.
            'lens': 'visable,narrow_band',
            'focal': 25, 'width': 5280, 'height': 3956, 'interval': 2, 'minutes': 30},
    'm30': {'name': 'Matrice 30', 'app': PILOT, 'drone': (67, 0), 'payload': 52, 'lens': 'wide',
            'focal': 24, 'width': 4000, 'height': 3000, 'interval': 2, 'minutes': 28},
    'm30t': {'name': 'Matrice 30T', 'app': PILOT, 'drone': (67, 1), 'payload': 53, 'lens': 'wide',
             'focal': 24, 'width': 4000, 'height': 3000, 'interval': 2, 'minutes': 28},
    'm4e': {'name': 'Matrice 4E', 'app': PILOT, 'drone': (99, 0), 'payload': 88, 'lens': 'visable',
            'focal': 24, 'width': 5280, 'height': 3956, 'interval': 0.7, 'minutes': 32},
    'm4t': {'name': 'Matrice 4T', 'app': PILOT, 'drone': (99, 1), 'payload': 89, 'lens': 'visable',
            'focal': 24, 'width': 4032, 'height': 3024, 'interval': 0.7, 'minutes': 32},
    'mavic3': {'name': 'Mavic 3 / 3 Classic / 3 Pro', 'app': FLY,
               'focal': 24, 'width': 5280, 'height': 3956, 'minutes': 28},
    'air3': {'name': 'Air 3', 'app': FLY, 'focal': 24, 'width': 4032, 'height': 3024, 'minutes': 28},
    'air3s': {'name': 'Air 3S', 'app': FLY, 'focal': 24, 'width': 4096, 'height': 3072, 'minutes': 28},
    'mini4pro': {'name': 'Mini 4 Pro', 'app': FLY, 'focal': 24, 'width': 4032, 'height': 3024, 'minutes': 20},
    'mini5pro': {'name': 'Mini 5 Pro', 'app': FLY, 'focal': 24, 'width': 4096, 'height': 3072, 'minutes': 20},
}

# name: (default, lowest, highest)
SETTINGS = {
    'height': (80, 15, 500),
    'front_overlap': (80, 50, 95),
    'side_overlap': (70, 40, 95),
    'speed': (8, 1, 15),
}

FLY_MAX_POINTS = 180      # DJI Fly refuses more than 200
FLY_PHOTO_SECONDS = 2     # stop, photo, go
ACCELERATION = 2.0        # m/s2, cautious
MAX_PHOTOS = 5000
MAX_EXTENT = 10000        # metres. Beyond this the flat approximation is no longer good enough.


class FlightPlanError(ValueError):
    pass


def _number(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number):
        raise FlightPlanError(_('%(name)s must be a number.') % {'name': label})
    return number


def read_settings(params):
    """ Checks the settings of a request. Direction is None when it should be chosen automatically. """
    drone = params.get('drone') or 'm3e'
    if drone not in DRONES:
        raise FlightPlanError(_('Unknown drone model.'))

    settings = {'drone': drone}
    labels = {'height': _('Height'), 'front_overlap': _('Front overlap'),
              'side_overlap': _('Side overlap'), 'speed': _('Speed')}
    for name, (default, low, high) in SETTINGS.items():
        value = params.get(name)
        value = default if value in (None, '') else _number(value, labels[name])
        if not low <= value <= high:
            raise FlightPlanError(_('%(name)s must be between %(low)s and %(high)s.') % {
                'name': labels[name], 'low': low, 'high': high})
        settings[name] = value
    # Some DJI Fly versions reject a height with decimals
    settings['height'] = int(round(settings['height']))

    direction = params.get('direction')
    settings['direction'] = None if direction in (None, '') else _number(direction, _('Direction')) % 180
    return settings


def _positions(coordinates):
    points = []
    for position in coordinates:
        lon, lat = float(position[0]), float(position[1])
        if not (-180 <= lon <= 180 and -85 <= lat <= 85):
            raise FlightPlanError(_('The coordinates of this plan are not longitude and latitude in degrees (WGS84).'))
        if not points or points[-1] != (lon, lat):
            points.append((lon, lat))
    return points


def _read_shapes(collection):
    """ Returns (polygons, lines, other) where each polygon is its outer ring """
    polygons, lines, other, holes = [], [], 0, 0

    def add(geometry):
        nonlocal other, holes
        kind = (geometry or {}).get('type')
        if kind == 'GeometryCollection':
            for child in geometry.get('geometries') or []:
                add(child)
            return
        coordinates = (geometry or {}).get('coordinates')
        if kind in ('Polygon', 'MultiPolygon'):
            for rings in ([coordinates] if kind == 'Polygon' else coordinates):
                polygons.append(_positions(rings[0]))
                holes += len(rings) - 1
        elif kind in ('LineString', 'MultiLineString'):
            for line in ([coordinates] if kind == 'LineString' else coordinates):
                lines.append(_positions(line))
        else:
            other += 1

    try:
        for feature in (collection or {}).get('features') or []:
            add(feature.get('geometry'))
    except FlightPlanError:
        raise
    except (TypeError, ValueError, IndexError, KeyError, AttributeError):
        raise FlightPlanError(_('The coordinates of this plan cannot be read.'))
    return polygons, lines, other, holes


class _Plane:
    """ Flat coordinates in metres around the middle of the site """
    def __init__(self, points):
        lons, lats = [p[0] for p in points], [p[1] for p in points]
        self.lon = (min(lons) + max(lons)) / 2
        self.lat = (min(lats) + max(lats)) / 2
        lat = math.radians(self.lat)
        # Length of a degree on the WGS84 ellipsoid
        self.ky = 111132.92 - 559.82 * math.cos(2 * lat) + 1.175 * math.cos(4 * lat)
        self.kx = 111412.84 * math.cos(lat) - 93.5 * math.cos(3 * lat)
        if max((max(lons) - min(lons)) * self.kx, (max(lats) - min(lats)) * self.ky) > MAX_EXTENT:
            raise FlightPlanError(_('This plan is more than 10 km across. Split it into smaller plans.'))

    def to_metres(self, point):
        return (point[0] - self.lon) * self.kx, (point[1] - self.lat) * self.ky

    def to_degrees(self, point):
        return self.lon + point[0] / self.kx, self.lat + point[1] / self.ky


def _best_direction(area):
    """ Compass direction that gives the fewest lines: along the side across which the area is narrowest """
    hull = list(area.convex_hull.exterior.coords)
    best = None
    for (x0, y0), (x1, y1) in zip(hull, hull[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 0.01:
            continue
        nx, ny = -(y1 - y0) / length, (x1 - x0) / length
        across = [x * nx + y * ny for x, y in hull]
        width = max(across) - min(across)
        if best is None or width < best[0] - 0.01:
            best = (width, math.degrees(math.atan2(x1 - x0, y1 - y0)) % 180)
    return best[1]


def _survey_lines(area, direction, line_spacing, photo_spacing):
    """ Parallel lines that cover the area, in flying order, each as (start, end) """
    # Turn the area so that the lines run along x
    turned = affinity.rotate(area, direction - 90, origin=(0, 0))
    x0, y0, x1, y1 = turned.bounds
    steps = max(1, math.ceil((y1 - y0) / line_spacing - 1e-6))
    step = (y1 - y0) / steps

    lines = []
    for i in range(steps + 1):
        y = y0 + i * step
        # Everything nearer to this line than to the next one, so no corner is missed
        strip = turned.intersection(box(x0 - 1, y - step / 2, x1 + 1, y + step / 2))
        spans = []
        for part in sorted(getattr(strip, 'geoms', [strip]), key=lambda g: g.bounds[0] if not g.is_empty else 0):
            if part.is_empty or part.area < 1e-6:
                continue
            # One more photo at both ends: the edge of the area needs overlap too
            start, end = part.bounds[0] - photo_spacing, part.bounds[2] + photo_spacing
            if spans and start <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([start, end])
        row = [((a, y), (b, y)) for a, b in spans]
        # Start from the end that is nearer to where the previous line stopped
        if row and lines and math.dist(lines[-1][1], row[-1][1]) < math.dist(lines[-1][1], row[0][0]):
            row = [(b, a) for a, b in reversed(row)]
        lines += row

    back = math.radians(90 - direction)
    cos, sin = math.cos(back), math.sin(back)

    def turn_back(p):
        return p[0] * cos - p[1] * sin, p[0] * sin + p[1] * cos
    return [(turn_back(a), turn_back(b)) for a, b in lines]


def _photo_points(path, spacing):
    """ Points at most `spacing` apart along a path, keeping its corners """
    points = [path[0]]
    for a, b in zip(path, path[1:]):
        count = max(1, math.ceil(math.dist(a, b) / spacing - 1e-6))
        points += [(a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count) for i in range(1, count + 1)]
    return points


def _leg_seconds(distance, speed):
    """ Time from a stop to the next stop """
    if distance < speed * speed / ACCELERATION:
        return 2 * math.sqrt(distance / ACCELERATION)
    return distance / speed + speed / ACCELERATION


def _length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def build_plan(collection, settings):
    """
    Works out the flight. Returns a dict with the numbers to show, and under "flights"
    the files to write: {'points': [(lon, lat)], 'runs': [(first, last, photo distance)]}
    """
    drone = DRONES[settings['drone']]
    height = settings['height']
    warnings = []

    rings, paths, other, holes = _read_shapes(collection)
    rings = [r for r in rings if len(r) >= 3]
    paths = [p for p in paths if len(p) >= 2]
    if not rings and not paths:
        raise FlightPlanError(_('This plan has no area or line to fly. Add a polygon or a line to it.'))

    plane = _Plane([p for shape in (rings or paths) for p in shape])

    # Ground seen by one photo. 43.27 mm is the diagonal of the 35 mm film that equivalent focal lengths refer to.
    diagonal = math.hypot(drone['width'], drone['height'])
    ground_width = height * 43.27 * drone['width'] / diagonal / drone['focal']
    ground_height = height * 43.27 * drone['height'] / diagonal / drone['focal']
    photo_spacing = ground_height * (1 - settings['front_overlap'] / 100)
    line_spacing = ground_width * (1 - settings['side_overlap'] / 100)
    # DJI Pilot 2 files hold one decimal. Round down so that the overlap is never less than asked.
    photo_spacing = max(0.5, math.floor(photo_spacing * 10) / 10)

    direction = None
    area = 0
    if rings:
        shapes = [Polygon([plane.to_metres(p) for p in r]) for r in rings]
        if any(not s.is_valid or s.area < 1 for s in shapes):
            raise FlightPlanError(_('The area of this plan crosses itself or is empty. Draw it again.'))
        merged = unary_union(shapes)
        area = merged.area
        parts = list(getattr(merged, 'geoms', [merged]))
        if (merged.bounds[2] - merged.bounds[0]) * (merged.bounds[3] - merged.bounds[1]) / (photo_spacing * line_spacing) > MAX_PHOTOS * 20:
            raise FlightPlanError(_('This flight is too large. Fly higher or split the plan.'))
        direction = settings['direction']
        runs = []
        for part in parts:
            heading = _best_direction(part) if direction is None else direction
            runs += [list(line) for line in _survey_lines(part, heading, line_spacing, photo_spacing)]
        if direction is None and len(parts) == 1:
            direction = heading
        warnings.append(_('The drone flies up to %(metres)s m outside the area, so that its edges are fully covered.') % {
            'metres': math.ceil(photo_spacing)})
        if paths:
            warnings.append(_('The lines in this plan are not flown, only its areas.'))
        if holes:
            warnings.append(_('Holes in the area are flown over like the rest.'))
    else:
        runs = [[plane.to_metres(p) for p in path] for path in paths]
        if sum(_length(r) for r in runs) < 1:
            raise FlightPlanError(_('The line of this plan is too short.'))
        warnings.append(_('The drone follows the line once. For a map, use an area instead of a line.'))
    if other:
        warnings.append(_('Points in this plan are not flown.'))

    distance = sum(_length(r) for r in runs)
    if distance / photo_spacing > MAX_PHOTOS:
        raise FlightPlanError(_('This flight needs more than %(count)s photos. Fly higher or split the plan.') % {'count': MAX_PHOTOS})

    speed = settings['speed']
    if drone['app'] == PILOT:
        fastest = math.floor(10 * photo_spacing / drone['interval']) / 10
        if speed > fastest:
            speed = max(0.5, fastest)
            warnings.append(_('Speed lowered to %(speed)s m/s, the fastest at which this camera keeps up with the overlap.') % {'speed': speed})

        points, triggers = [], []
        for run in runs:
            triggers.append((len(points), len(points) + len(run) - 1, photo_spacing))
            points += run
        flights = [(points, triggers)]
        photos = sum(math.floor(_length(run) / photo_spacing + 1e-6) + 1 for run in runs)
        pause = 0
    else:
        points = []
        for run in runs:
            for p in _photo_points(run, photo_spacing):
                if not points or math.dist(points[-1], p) > 0.1:
                    points.append(p)
        photos = len(points)
        pause = FLY_PHOTO_SECONDS
        # A new file when DJI Fly would refuse the points or the battery would run out
        flights, current, seconds = [], [], 0
        for p in points:
            leg = pause + (_leg_seconds(math.dist(current[-1], p), speed) if current else 0)
            if current and (len(current) >= FLY_MAX_POINTS or seconds + leg > drone['minutes'] * 60):
                flights.append((current, []))
                current, seconds, leg = [], 0, pause
            current.append(p)
            seconds += leg
        if len(current) == 1 and flights:
            # DJI Fly needs at least two points
            current.insert(0, flights[-1][0].pop())
        flights.append((current, []))
        warnings.append(_('In DJI Fly, set the camera to single photo before starting. The drone stops for each photo.'))

    result = []
    for points, triggers in flights:
        seconds = len(points) * pause + sum(_leg_seconds(math.dist(a, b), speed) for a, b in zip(points, points[1:]))
        result.append({
            'points': [plane.to_degrees(p) for p in points],
            'runs': triggers,
            'distance': _length(points),
            'seconds': seconds,
        })
    minutes = sum(f['seconds'] for f in result) / 60
    batteries = len(result) if drone['app'] == FLY else math.ceil(minutes / drone['minutes'])

    warnings.append(_('The height is measured from the take-off point and does not follow the ground. On a slope, take off from the highest part of the site.'))
    if height > 120:
        warnings.append(_('Many countries limit drones to 120 m above ground. Check your local rules.'))

    return {
        'drone': settings['drone'],
        'app': drone['app'],
        'height': height,
        'speed': speed,
        'direction': None if direction is None else round(direction),
        'photo_spacing': photo_spacing,
        'line_spacing': round(line_spacing, 1) if rings else None,
        'gsd': round(100 * ground_width / drone['width'], 1),
        'area': round(area),
        'lines': len(runs),
        'photos': photos,
        'distance': round(sum(f['distance'] for f in result)),
        'minutes': round(minutes, 1),
        'batteries': batteries,
        'outline': rings or [],
        'warnings': warnings,
        'flights': result,
    }


# --- Files ---------------------------------------------------------------------------------------

def _xml(tag, *children):
    content = ''.join(children) if all(isinstance(c, str) for c in children) else str(children[0])
    return '<wpml:%s>%s</wpml:%s>' % (tag, content, tag)


def _action_group(number, first, last, trigger, actions, mode='sequence'):
    return _xml('actionGroup',
                _xml('actionGroupId', number), _xml('actionGroupStartIndex', first),
                _xml('actionGroupEndIndex', last), _xml('actionGroupMode', mode),
                _xml('actionTrigger', trigger), actions)


def _camera_down(app, action_id):
    return _xml('action', _xml('actionId', action_id), _xml('actionActuatorFunc', 'gimbalRotate'), _xml(
        'actionActuatorFuncParam',
        _xml('gimbalHeadingYawBase', 'north' if app == PILOT else 'aircraft'),
        _xml('gimbalRotateMode', 'absoluteAngle'),
        _xml('gimbalPitchRotateEnable', 1), _xml('gimbalPitchRotateAngle', -90),
        _xml('gimbalRollRotateEnable', 0 if app == PILOT else 1), _xml('gimbalRollRotateAngle', 0),
        _xml('gimbalYawRotateEnable', 0), _xml('gimbalYawRotateAngle', 0),
        _xml('gimbalRotateTimeEnable', 0), _xml('gimbalRotateTime', 0),
        _xml('payloadPositionIndex', 0)))


def _take_photo(action_id, lens=None):
    return _xml('action', _xml('actionId', action_id), _xml('actionActuatorFunc', 'takePhoto'), _xml(
        'actionActuatorFuncParam',
        _xml('payloadPositionIndex', 0),
        _xml('payloadLensIndex', lens) if lens else '',
        _xml('useGlobalPayloadLensIndex', 0)))


def _actions(drone, flight):
    """ Camera actions of each point. Both files need the same ones. """
    reach = _xml('actionTriggerType', 'reachPoint')
    groups = [[] for p in flight['points']]
    if drone['app'] == PILOT:
        groups[0].append(_action_group(0, 0, 0, reach, _camera_down(PILOT, 0)))
        for number, (first, last, spacing) in enumerate(flight['runs'], 1):
            trigger = _xml('actionTriggerType', 'multipleDistance') + _xml('actionTriggerParam', '%.1f' % spacing)
            groups[first].append(_action_group(number, first, last, trigger, _take_photo(0, drone['lens'])))
    else:
        # DJI Fly numbers from 1, and action ids are unique within the file
        # The second action keeps the camera down until the last point, as in DJI Fly's own files
        groups[0].append(_action_group(1, 0, 0, reach, _camera_down(FLY, 1), 'parallel'))
        groups[0].append(_action_group(2, 0, len(groups) - 1, reach, _xml(
            'action', _xml('actionId', 2), _xml('actionActuatorFunc', 'gimbalEvenlyRotate'), _xml(
                'actionActuatorFuncParam', _xml('gimbalPitchRotateAngle', -90), _xml('gimbalRollRotateAngle', 0),
                _xml('payloadPositionIndex', 0))), 'parallel'))
        for i, group in enumerate(groups):
            group.append(_action_group(i + 3, i, i, reach, _take_photo(i + 3), 'parallel'))
    return [''.join(g) for g in groups]


def _mission_config(drone, plan, executable):
    parts = [
        _xml('flyToWaylineMode', 'safely'),
        _xml('finishAction', 'goHome'),
        _xml('exitOnRCLost', 'executeLostAction'),
        _xml('executeRCLostAction', 'goBack'),
    ]
    if drone['app'] == PILOT:
        parts.append(_xml('takeOffSecurityHeight', min(20, plan['height'])))
        if executable:
            parts.append(_xml('globalRTHHeight', max(100, plan['height'])))
    parts.append(_xml('globalTransitionalSpeed', plan['speed']))
    # DJI Fly writes 68 for all its drones
    number, sub = drone.get('drone', (68, 0))
    parts.append(_xml('droneInfo', _xml('droneEnumValue', number), _xml('droneSubEnumValue', sub)))
    if drone['app'] == PILOT:
        parts.append(_xml('payloadInfo', _xml('payloadEnumValue', drone['payload']),
                          _xml('payloadSubEnumValue', 0), _xml('payloadPositionIndex', 0)))
    return _xml('missionConfig', *parts)


def _document(app, content):
    namespace = 'http://www.dji.com/wpmz/1.0.2' if app == PILOT else 'http://www.uav.com/wpmz/1.0.2'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:wpml="%s"><Document>%s</Document></kml>\n' % (namespace, content))


def _point(position):
    return '<Point><coordinates>%.9f,%.9f</coordinates></Point>' % position


def _template(drone, plan, flight, actions, author):
    now = int(time.time() * 1000)
    head = (_xml('author', escape(author)) + _xml('createTime', now) + _xml('updateTime', now) +
            _mission_config(drone, plan, False))
    if drone['app'] == FLY:
        return _document(FLY, head)

    height = plan['height']
    placemarks = ''.join(
        '<Placemark>' + _point(p) + _xml('index', i) +
        _xml('ellipsoidHeight', height) + _xml('height', height) +
        _xml('useGlobalHeight', 1) + _xml('useGlobalSpeed', 1) + _xml('useGlobalHeadingParam', 1) +
        _xml('useGlobalTurnParam', 1) + _xml('gimbalPitchAngle', -90) + actions[i] + '</Placemark>'
        for i, p in enumerate(flight['points']))
    return _document(PILOT, head + '<Folder>' + ''.join([
        _xml('templateType', 'waypoint'),
        _xml('templateId', 0),
        _xml('waylineCoordinateSysParam', _xml('coordinateMode', 'WGS84'), _xml('heightMode', 'relativeToStartPoint')),
        _xml('autoFlightSpeed', plan['speed']),
        _xml('globalHeight', height),
        _xml('gimbalPitchMode', 'usePointSetting'),
        _xml('globalWaypointHeadingParam', _xml('waypointHeadingMode', 'followWayline'),
             _xml('waypointHeadingPathMode', 'followBadArc')),
        _xml('globalWaypointTurnMode', 'toPointAndStopWithDiscontinuityCurvature'),
        _xml('globalUseStraightLine', 1),
        placemarks,
        _xml('payloadParam', _xml('payloadPositionIndex', 0), _xml('imageFormat', drone['lens'])) if drone['lens'] else '',
    ]) + '</Folder>')


def _waylines(drone, plan, flight, actions):
    pilot = drone['app'] == PILOT
    if pilot:
        heading = _xml('waypointHeadingMode', 'followWayline') + _xml('waypointHeadingPathMode', 'followBadArc')
        turn = 'toPointAndStopWithDiscontinuityCurvature'
        gimbal = ''
    else:
        # As in the files DJI Fly writes
        heading = (_xml('waypointHeadingMode', 'followWayline') + _xml('waypointHeadingAngle', 0) +
                   _xml('waypointPoiPoint', '0.000000,0.000000,0.000000') + _xml('waypointHeadingAngleEnable', 1) +
                   _xml('waypointHeadingPathMode', 'followBadArc') + _xml('waypointHeadingPoiIndex', 0))
        turn = 'toPointAndStopWithContinuityCurvature'
        gimbal = _xml('waypointGimbalHeadingParam', _xml('waypointGimbalPitchAngle', -90), _xml('waypointGimbalYawAngle', 0))

    placemarks = ''.join(
        '<Placemark>' + _point(p) + _xml('index', i) + _xml('executeHeight', plan['height']) +
        _xml('waypointSpeed', plan['speed']) + _xml('waypointHeadingParam', heading) +
        _xml('waypointTurnParam', _xml('waypointTurnMode', turn), _xml('waypointTurnDampingDist', 0)) +
        _xml('useStraightLine', 1 if pilot else 0) + actions[i] + gimbal + '</Placemark>'
        for i, p in enumerate(flight['points']))
    return _document(drone['app'], _mission_config(drone, plan, True) + '<Folder>' + ''.join([
        _xml('templateId', 0),
        _xml('executeHeightMode', 'relativeToStartPoint'),
        _xml('waylineId', 0),
        # DJI Pilot 2 shows the progress of the flight from these two
        _xml('distance', '%.1f' % flight['distance']),
        _xml('duration', '%.1f' % flight['seconds']),
        _xml('autoFlightSpeed', plan['speed']),
        placemarks,
    ]) + '</Folder>')


def _kmz(drone, plan, flight, author):
    actions = _actions(drone, flight)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('wpmz/template.kml', _template(drone, plan, flight, actions, author))
        z.writestr('wpmz/waylines.wpml', _waylines(drone, plan, flight, actions))
    return buffer.getvalue()


def build_file(name, plan, author='WebODM'):
    """ Returns (file name, content): a KMZ, or a ZIP of several when one flight is not enough """
    drone = DRONES[plan['drone']]
    base = re.sub(r'[^A-Za-z0-9_-]+', '_', name or '').strip('_')[:60] or 'mission'
    files = [_kmz(drone, plan, flight, author) for flight in plan['flights']]
    if len(files) == 1:
        return base + '.kmz', files[0]

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        for i, content in enumerate(files, 1):
            z.writestr('%s_flight_%02d.kmz' % (base, i), content)
    return base + '_flights.zip', buffer.getvalue()
