"""
Reads design files (DXF, GeoJSON, zipped Shapefile): what they contain, their
GeoJSON for the map, and the heights that describe a design surface.
"""
import json
import math
import os
import re
import zipfile

import numpy as np
from osgeo import gdal, ogr, osr

# Above this the browser can't draw the overlay: the faces of a surface are left out first
MAX_MAP_FEATURES = 50000
MAX_VERTICES = 3000000
# Lines and points without Z often carry the height in an attribute
HEIGHT_ATTRIBUTES = ('elevation', 'elev', 'level', 'contour', 'height', 'z', 'altitude', 'alt')

DRIVERS = {
    'dxf': 'DXF',
    'geojson': 'GeoJSON',
    'json': 'GeoJSON',
    'zip': 'ESRI Shapefile',
}


class DesignError(Exception):
    pass


def spatial_reference(definition):
    """
    :param definition EPSG code or WKT
    """
    srs = osr.SpatialReference()
    try:
        failed = srs.ImportFromEPSG(definition) if isinstance(definition, int) else srs.ImportFromWkt(definition)
    except RuntimeError:
        failed = True
    if failed:
        raise DesignError("Unknown coordinate system: {}".format(definition))
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def transform_xy(points, source, target):
    """
    Horizontal transform only: heights never change here
    """
    points = np.asarray(points, dtype=np.float64)
    if len(points) == 0 or source.IsSame(target):
        return points
    result = points.copy()
    try:
        moved = osr.CoordinateTransformation(source, target).TransformPoints(points[:, :2].tolist())
    except RuntimeError as e:
        raise DesignError("The coordinates do not fit the coordinate system ({})".format(e))
    result[:, :2] = np.array(moved, dtype=np.float64)[:, :2]
    return result


def _dxf_encoding(path):
    # Since AutoCAD 2007 (AC1021) files are in UTF-8, older ones name their own code page
    with open(path, 'rb') as f:
        version = re.search(rb'\$ACADVER\s+1\s+AC(\d+)', f.read(65536))
    return 'UTF-8' if version and int(version.group(1)) >= 1021 else None


def open_design(path, extension):
    """
    :return list of (dataset, layer, srs or None). Keep the dataset while the layer is in use
    """
    driver = DRIVERS.get(extension)
    if driver is None:
        raise DesignError("Unsupported design file: {}".format(extension))

    path = os.path.abspath(path)
    sources = [path]
    if extension == 'zip':
        try:
            with zipfile.ZipFile(path) as z:
                sources = ['/vsizip/{{{}}}/{}'.format(path, name) for name in z.namelist()
                           if name.lower().endswith('.shp') and not name.startswith('__MACOSX')]
        except zipfile.BadZipFile:
            raise DesignError("This is not a zipped Shapefile.")

    result = []
    for source in sources:
        try:
            if extension == 'dxf':
                gdal.SetThreadLocalConfigOption('DXF_ENCODING', _dxf_encoding(path))
            dataset = gdal.OpenEx(source, gdal.OF_VECTOR, allowed_drivers=[driver])
        except RuntimeError:
            dataset = None
        finally:
            if extension == 'dxf':
                gdal.SetThreadLocalConfigOption('DXF_ENCODING', None)
        if dataset is None:
            raise DesignError("This file can't be read. It may be damaged or in another format (binary DXF files are not supported).")
        for i in range(dataset.GetLayerCount()):
            layer = dataset.GetLayer(i)
            srs = layer.GetSpatialRef()
            if srs is not None:
                srs = srs.Clone()
                srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            result.append((dataset, layer, srs))
    return result


def _flatten(geometry):
    """
    Simple parts of a geometry, with arcs as lines
    """
    if geometry is None or geometry.IsEmpty():
        return
    if geometry.HasCurveGeometry(True):
        geometry = geometry.GetLinearGeometry()
    flat = ogr.GT_Flatten(geometry.GetGeometryType())
    if flat in (ogr.wkbPoint, ogr.wkbLineString, ogr.wkbPolygon, ogr.wkbTriangle):
        yield flat, geometry
    else:
        for i in range(geometry.GetGeometryCount()):
            for part in _flatten(geometry.GetGeometryRef(i)):
                yield part


def _vertices(part):
    points = np.array(part.GetPoints() or [], dtype=np.float64)
    if len(points) and points.shape[1] == 2:
        points = np.column_stack((points, np.zeros(len(points))))
    return points


def _is_surface(geometry):
    return ogr.GT_Flatten(geometry.GetGeometryType()) in (ogr.wkbPolyhedralSurface, ogr.wkbTIN, ogr.wkbTriangle)


class DesignFeature:
    """
    kind: 'face' (corners of a triangle or quad), 'line', 'area', 'point' or 'text'
    heights: whether the points have heights
    """
    __slots__ = ('layer', 'kind', 'points', 'heights', 'text', 'color')

    def __init__(self, layer, kind, points, heights, text, color):
        self.layer = layer
        self.kind = kind
        self.points = points
        self.heights = heights
        self.text = text
        self.color = color


def iter_design(path, extension, epsg=None):
    """
    :return iterator of (srs, DesignFeature), in the coordinates of the file
    """
    vertices = 0
    for dataset, layer, srs in open_design(path, extension):
        if extension == 'dxf' or srs is None:
            if epsg is None:
                raise DesignError("Choose the coordinate system of this file.")
            srs = spatial_reference(epsg)

        names = {}
        definition = layer.GetLayerDefn()
        for i in range(definition.GetFieldCount()):
            field = definition.GetFieldDefn(i).GetName()
            names[field.lower()] = field
        height_field = next((names[n] for n in HEIGHT_ATTRIBUTES if n in names), None)

        for feature in layer:
            geometry = feature.GetGeometryRef()
            if geometry is None:
                continue

            name = feature.GetField(names['layer']) if 'layer' in names else None
            name = str(name) if name not in (None, '') else layer.GetName()
            subclasses = (feature.GetField('SubClasses') or '') if extension == 'dxf' else ''
            # Hatches have the name of their pattern as text
            text = (feature.GetField('Text') or '') if 'Text' in subclasses else ''
            style = feature.GetStyleString() or ''
            color = re.search(r'c:(#[0-9a-fA-F]{6})', style)
            color = color.group(1).lower() if color else ''

            has_z = geometry.GetCoordinateDimension() == 3
            attribute_z = None
            if not has_z and height_field is not None:
                try:
                    attribute_z = float(feature.GetField(height_field))
                except (TypeError, ValueError):
                    pass

            # A surface is made of 3DFACE entities or of a mesh
            surface = has_z and (_is_surface(geometry) or 'AcDbFace' in subclasses)
            for flat, part in _flatten(geometry):
                if flat in (ogr.wkbPolygon, ogr.wkbTriangle):
                    ring = part.GetGeometryRef(0)
                    points = _vertices(ring) if ring is not None else np.empty((0, 3))
                    kind = 'face' if surface or flat == ogr.wkbTriangle else 'area'
                else:
                    points = _vertices(part)
                    kind = 'text' if text else ('point' if flat == ogr.wkbPoint else 'line')

                if len(points) == 0 or not np.isfinite(points).all():
                    continue
                vertices += len(points)
                if vertices > MAX_VERTICES:
                    raise DesignError("This design is too detailed (more than {} points). Export only the layers you need.".format(MAX_VERTICES))

                heights = has_z
                if attribute_z is not None and math.isfinite(attribute_z):
                    points[:, 2] = attribute_z
                    heights = True
                yield srs, DesignFeature(name, kind, points, heights, text, color)


def read_design(path, extension, epsg=None):
    features = []
    srs = None
    for feature_srs, feature in iter_design(path, extension, epsg):
        if srs is None:
            srs = feature_srs
        elif feature_srs is not srs and not feature_srs.IsSame(srs):
            feature.points = transform_xy(feature.points, feature_srs, srs)
        features.append(feature)

    if not features:
        raise DesignError("This file has nothing that can be drawn.")

    # CAD files mix the design with flat lines at level 0 (title block, axes): they are not heights
    if any(f.heights and f.kind != 'text' and np.any(f.points[:, 2] != 0) for f in features):
        for f in features:
            if f.heights and not np.any(f.points[:, 2] != 0):
                f.heights = False
    else:
        for f in features:
            f.heights = False
    return srs, features


def describe_design(srs, features):
    """
    What the interface needs to know: layers, heights and position
    """
    layers = {}
    for f in features:
        info = layers.setdefault(f.layer, {'name': f.layer, 'features': 0, 'faces': 0, 'has_heights': False,
                                           'min_height': None, 'max_height': None})
        info['features'] += 1
        if f.heights and f.kind != 'text':
            info['has_heights'] = True
            if f.kind == 'face':
                info['faces'] += 1
            low, high = float(f.points[:, 2].min()), float(f.points[:, 2].max())
            info['min_height'] = low if info['min_height'] is None else min(low, info['min_height'])
            info['max_height'] = high if info['max_height'] is None else max(high, info['max_height'])

    corners = np.vstack([np.vstack((f.points[:, :2].min(axis=0), f.points[:, :2].max(axis=0))) for f in features])
    (x0, y0), (x1, y1) = corners.min(axis=0), corners.max(axis=0)
    box = transform_xy([[x0, y0], [x0, y1], [x1, y0], [x1, y1]], srs, spatial_reference(4326))
    if not np.isfinite(box).all() or np.abs(box[:, 0]).max() > 360 or np.abs(box[:, 1]).max() > 90:
        raise DesignError("The coordinates do not fit the coordinate system.")

    for info in layers.values():
        for key in ('min_height', 'max_height'):
            if info[key] is not None:
                info[key] = round(info[key], 3)

    return {
        'layers': sorted(layers.values(), key=lambda info: info['name']),
        'has_heights': any(info['has_heights'] for info in layers.values()),
        'extent': [float(box[:, 0].min()), float(box[:, 1].min()), float(box[:, 0].max()), float(box[:, 1].max())],
    }


def design_geojson(srs, features):
    """
    :return (GeoJSON in longitude and latitude, number of entities left out)
    """
    shown = features
    if len(shown) > MAX_MAP_FEATURES:
        shown = [f for f in shown if f.kind != 'face']
    shown = shown[:MAX_MAP_FEATURES]

    if shown:
        points = transform_xy(np.vstack([f.points for f in shown]), srs, spatial_reference(4326))
        if not np.isfinite(points[:, :2]).all():
            raise DesignError("The coordinates do not fit the coordinate system.")

    result = []
    start = 0
    for f in shown:
        end = start + len(f.points)
        coordinates = np.round(points[start:end, :2], 8).tolist()
        start = end
        if f.kind in ('point', 'text') and len(coordinates) == 1:
            geometry = {'type': 'Point', 'coordinates': coordinates[0]}
        elif f.kind in ('face', 'area') and len(coordinates) >= 4:
            geometry = {'type': 'Polygon', 'coordinates': [coordinates]}
        elif len(coordinates) >= 2:
            geometry = {'type': 'LineString', 'coordinates': coordinates}
        else:
            continue

        properties = {'Layer': f.layer}
        if f.text:
            properties['Text'] = f.text
        if f.heights:
            low, high = f.points[:, 2].min(), f.points[:, 2].max()
            properties['Height'] = '{:g}'.format(round(low, 3)) if high - low < 0.0005 else '{:g} - {:g}'.format(round(low, 3), round(high, 3))
        if f.color:
            properties['_color'] = f.color
        result.append({'type': 'Feature', 'properties': properties, 'geometry': geometry})

    return {'type': 'FeatureCollection', 'features': result}, len(features) - len(shown)


def inspect_design(path, extension, epsg=None):
    """
    :return (description, GeoJSON text for the map, or None when the browser reads the file itself)
    """
    try:
        srs, features = read_design(path, extension, epsg)
        description = describe_design(srs, features)
    except RuntimeError as e: # from GDAL
        raise DesignError("This file can't be read: {}".format(e))
    geojson = None
    if extension == 'dxf':
        data, left_out = design_geojson(srs, features)
        description['left_out'] = left_out
        geojson = json.dumps(data, separators=(',', ':'))
    return description, geojson
