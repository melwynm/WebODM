"""
Compares the terrain of a survey with a design surface: cut and fill volumes inside
an area, and elevation profiles along a line.

Differences are survey minus design: where the survey is higher the ground must be
cut, where it is lower it must be filled. Cut and fill are positive, net = cut - fill.
"""
import base64
import io
import math

import numpy as np

from .design_drawings import DesignError, read_design, spatial_reference, transform_xy
from .geoid import geoid_undulation

# Larger areas are computed with larger cells
MAX_CELLS = 16000000
IMAGE_LONG_SIDE = 1024
PROFILE_MAX_SAMPLES = 600
# Two design surfaces closer than this are the same surface
SAME_SURFACE = 0.05

CUT_COLOR = (220, 60, 61)
FILL_COLOR = (37, 125, 224)
LEVEL_COLOR = (239, 239, 239)


def _triangles_of(feature):
    corners = feature.points
    if len(corners) > 3 and np.array_equal(corners[0, :2], corners[-1, :2]):
        corners = corners[:-1]
    for i in range(1, len(corners) - 1):
        yield corners[[0, i, i + 1]]


def _densify(points, step):
    """
    Points along the long sides of a line, so that triangles do not cross it
    """
    result = [points[:1]]
    for a, b in zip(points[:-1], points[1:]):
        count = min(1000, max(1, int(math.ceil(np.hypot(*(b[:2] - a[:2])) / step))))
        result.append(a + (b - a) * (np.arange(1, count + 1) / count)[:, None])
    return np.vstack(result)


def design_triangles(path, extension, epsg, target_wkt, layer=None):
    """
    :param layer name of the only layer to use, or None for all
    :return (n x 3 x 3 array of triangle corners in the target coordinates,
             layer number of each triangle, 'faces' or 'points')
    """
    srs, features = read_design(path, extension, epsg)
    features = [f for f in features if f.heights and f.kind != 'text' and (not layer or f.layer == layer)]
    if not features:
        raise DesignError("This design has no heights{}, so it can't be compared with the terrain.".format(
            ' on the layer "{}"'.format(layer) if layer else ''))

    target = spatial_reference(target_wkt)
    # Heights of a drawing in feet are in feet too
    unit = srs.GetLinearUnits() if srs.IsProjected() else 1.0
    names = sorted({f.layer for f in features})

    faces = [f for f in features if f.kind == 'face']
    if faces:
        triangles = []
        owners = []
        for f in faces:
            for triangle in _triangles_of(f):
                triangles.append(triangle)
                owners.append(names.index(f.layer))
        triangles = np.array(triangles, dtype=np.float64)
        corners = transform_xy(triangles.reshape(-1, 3), srs, target)
        corners[:, 2] *= unit
        return corners.reshape(-1, 3, 3), np.array(owners), 'faces'

    from scipy.spatial import Delaunay, QhullError

    everything = np.vstack([f.points for f in features])
    size = np.ptp(everything[:, :2], axis=0)
    step = max(float(np.hypot(*size)) / 400, 1e-9)
    points = np.vstack([_densify(f.points, step) if f.kind in ('line', 'area') and len(f.points) > 1 else f.points for f in features])
    points = transform_xy(points, srs, target)
    points[:, 2] *= unit
    _, unique = np.unique(np.round(points[:, :2], 4), axis=0, return_index=True)
    points = points[np.sort(unique)]
    if len(points) < 3:
        raise DesignError("This design needs at least 3 points with heights to make a surface.")
    try:
        mesh = Delaunay(points[:, :2] - points[:, :2].mean(axis=0))
    except QhullError:
        raise DesignError("The heights of this design are all on one line, so they don't make a surface.")
    return points[mesh.simplices], np.zeros(len(mesh.simplices), dtype=int), 'points'


def rasterize_triangles(triangles, owners, transform, shape):
    """
    Design height at the center of each cell, NaN outside of the design
    :return (heights, cells where two layers have different heights)
    """
    height, width = shape
    result = np.full(shape, np.nan, dtype=np.float32)
    layers = np.full(shape, -1, dtype=np.int32)
    conflicts = np.zeros(shape, dtype=bool)

    # In cells, where the center of the first is 0, 0
    px = (triangles[:, :, 0] - transform.c) / transform.a - 0.5
    py = (triangles[:, :, 1] - transform.f) / transform.e - 0.5
    pz = triangles[:, :, 2]

    tolerance = 1e-9
    c0 = np.maximum(np.ceil(px.min(axis=1) - 1e-6), 0).astype(np.int64)
    c1 = np.minimum(np.floor(px.max(axis=1) + 1e-6), width - 1).astype(np.int64)
    r0 = np.maximum(np.ceil(py.min(axis=1) - 1e-6), 0).astype(np.int64)
    r1 = np.minimum(np.floor(py.max(axis=1) + 1e-6), height - 1).astype(np.int64)
    area = (px[:, 1] - px[:, 0]) * (py[:, 2] - py[:, 0]) - (px[:, 2] - px[:, 0]) * (py[:, 1] - py[:, 0])

    for i in np.nonzero((c0 <= c1) & (r0 <= r1) & (np.abs(area) > 1e-12))[0]:
        xs = np.arange(c0[i], c1[i] + 1)
        ys = np.arange(r0[i], r1[i] + 1)[:, None]
        x, y = px[i], py[i]
        u = ((xs - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (ys - y[0])) / area[i]
        v = ((x[1] - x[0]) * (ys - y[0]) - (xs - x[0]) * (y[1] - y[0])) / area[i]
        inside = (u >= -tolerance) & (v >= -tolerance) & (u + v <= 1 + tolerance)
        if not inside.any():
            continue
        z = (pz[i, 0] + u * (pz[i, 1] - pz[i, 0]) + v * (pz[i, 2] - pz[i, 0])).astype(np.float32)
        window = (slice(r0[i], r1[i] + 1), slice(c0[i], c1[i] + 1))
        previous, previous_layer = result[window], layers[window]
        other = inside & (previous_layer >= 0) & (previous_layer != owners[i])
        if other.any():
            conflicts[window] |= other & (np.abs(previous - z) > SAME_SURFACE)
        previous[inside] = z[inside]
        previous_layer[inside] = owners[i]
    return result, conflicts


def sample_triangles(triangles, points):
    """
    Design height at each point, NaN outside of the design
    """
    result = np.full(len(points), np.nan)
    low, high = triangles[:, :, :2].min(axis=1), triangles[:, :, :2].max(axis=1)
    near = np.all((high >= points.min(axis=0) - 1e-6) & (low <= points.max(axis=0) + 1e-6), axis=1)
    triangles, low, high = triangles[near], low[near], high[near]
    for i, p in enumerate(points):
        candidates = triangles[np.all((low <= p + 1e-6) & (high >= p - 1e-6), axis=1)]
        if not len(candidates):
            continue
        a, b, c = candidates[:, 0], candidates[:, 1], candidates[:, 2]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        with np.errstate(divide='ignore', invalid='ignore'):
            u = ((p[0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (p[1] - a[:, 1])) / area
            v = ((b[:, 0] - a[:, 0]) * (p[1] - a[:, 1]) - (p[0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / area
            inside = (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
        hits = np.nonzero(inside)[0]
        if len(hits):
            k = hits[-1]
            result[i] = a[k, 2] + u[k] * (b[k, 2] - a[k, 2]) + v[k] * (c[k, 2] - a[k, 2])
    return result


def _height_hint(median, undulation, survey_heights):
    """
    A constant difference over the whole area is rarely earth to move: name the likely cause
    """
    # Real earthworks come on top of the constant part
    near = max(2.0, abs(median) / 2)
    if survey_heights == 'same' and abs(undulation) >= 3 and abs(median - undulation) <= near:
        return 'gps_heights'
    if survey_heights == 'gps' and abs(undulation) >= 3 and abs(median + undulation) <= near:
        return 'sea_level_heights'
    if abs(median) >= 10:
        return 'different_reference'
    return None


def _open_dem(path):
    import rasterio

    dem = rasterio.open(path)
    if dem.crs is None or not dem.crs.is_projected:
        dem.close()
        raise DesignError("The elevation model of this survey has no metric coordinate system.")
    return dem


def _design(dem, design):
    return design_triangles(design['path'], design['extension'], design.get('epsg'), dem.crs.to_wkt(), design.get('layer'))


def _difference_image(difference, inside, transform, crs, tolerance):
    from PIL import Image
    from rasterio.enums import Resampling
    from rasterio.warp import calculate_default_transform, reproject, transform_bounds

    valid = ~np.isnan(difference)
    limit = float(np.percentile(np.abs(difference[valid]), 98))
    limit = max(limit, tolerance * 4, 0.1)

    height, width = difference.shape
    bounds = (transform.c, transform.f + height * transform.e, transform.c + width * transform.a, transform.f)
    scale = min(1.0, IMAGE_LONG_SIDE / max(height, width))
    target, columns, rows = calculate_default_transform(
        crs, 'EPSG:3857', width, height, *bounds,
        dst_width=max(1, int(round(width * scale))), dst_height=max(1, int(round(height * scale))))
    warped = np.full((rows, columns), np.nan, dtype=np.float32)
    reproject(difference.astype(np.float32), warped, src_transform=transform, src_crs=crs, src_nodata=np.nan,
              dst_transform=target, dst_crs='EPSG:3857', dst_nodata=np.nan,
              resampling=Resampling.average if scale < 1 else Resampling.nearest)

    shown = ~np.isnan(warped)
    strength = np.clip(np.abs(np.nan_to_num(warped)) / limit, 0, 1)
    strength[np.abs(np.nan_to_num(warped)) <= tolerance] = 0
    pole = np.where((np.nan_to_num(warped) > 0)[..., None], np.array(CUT_COLOR), np.array(FILL_COLOR))
    color = np.array(LEVEL_COLOR) + (pole - np.array(LEVEL_COLOR)) * strength[..., None]
    rgba = np.dstack((color, np.where(shown, 205, 0))).astype(np.uint8)

    output = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(output, 'PNG', optimize=True)
    west, south, east, north = transform_bounds(
        'EPSG:3857', 'EPSG:4326', target.c, target.f + rows * target.e, target.c + columns * target.a, target.f)
    return {
        'url': 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii'),
        'bounds': [[south, west], [north, east]],
        'limit': round(limit, 3),
    }


def compare_with_design(dem_path, polygon, design, survey_heights='same', offset=0.0, tolerance=0.05):
    """
    :param polygon longitude and latitude of the corners of the area
    :param design {path, extension, epsg, layer}
    :param survey_heights 'same' as the design, or 'gps' when the survey has ellipsoidal
           heights and the design has heights above sea level
    :param offset meters added to the design heights
    :param tolerance differences up to this are not earth to move
    """
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.features import geometry_mask
    from rasterio.windows import Window, from_bounds

    with _open_dem(dem_path) as dem:
        crs = spatial_reference(dem.crs.to_wkt())
        wgs84 = spatial_reference(4326)
        ring = transform_xy([[float(p[0]), float(p[1])] for p in polygon], wgs84, crs)
        if len(ring) < 3:
            raise DesignError("Draw an area with at least 3 points.")
        if not np.isfinite(ring).all():
            raise DesignError("The area is outside of the survey.")

        left, bottom = ring.min(axis=0)
        right, top = ring.max(axis=0)
        window = from_bounds(left, bottom, right, top, transform=dem.transform)
        col, row = int(math.floor(window.col_off)), int(math.floor(window.row_off))
        col_end, row_end = int(math.ceil(window.col_off + window.width)), int(math.ceil(window.row_off + window.height))
        full_area = 0.5 * abs(float(np.dot(ring[:, 0] - left, np.roll(ring[:, 1] - bottom, 1)) -
                                    np.dot(ring[:, 1] - bottom, np.roll(ring[:, 0] - left, 1))))

        # Only the part over the survey
        cropped = col < 0 or row < 0 or col_end > dem.width or row_end > dem.height
        col, row = max(col, 0), max(row, 0)
        col_end, row_end = min(col_end, dem.width), min(row_end, dem.height)
        if col >= col_end or row >= row_end:
            raise DesignError("The area is outside of the survey.")
        window = Window(col, row, col_end - col, row_end - row)
        factor = max(1.0, math.sqrt(window.width * window.height / MAX_CELLS))
        shape = (max(1, int(round(window.height / factor))), max(1, int(round(window.width / factor))))
        survey = dem.read(1, window=window, out_shape=shape, masked=True, resampling=Resampling.average if factor > 1 else Resampling.nearest)
        transform = dem.window_transform(window) * rasterio.Affine.scale(window.width / shape[1], window.height / shape[0])
        survey = np.ma.filled(survey.astype(np.float64), np.nan)

        inside = geometry_mask([{'type': 'Polygon', 'coordinates': [ring.tolist() + [ring[0].tolist()]]}],
                               out_shape=shape, transform=transform, invert=True)
        if not inside.any():
            raise DesignError("The area is too small for the resolution of this survey.")

        triangles, owners, source = _design(dem, design)
        surface, conflicts = rasterize_triangles(triangles, owners, transform, shape)

        center = transform_xy([[(left + right) / 2, (bottom + top) / 2]], crs, wgs84)[0]
        undulation = float(geoid_undulation(center[0], center[1])[0])
        if survey_heights == 'gps':
            survey = survey - undulation

        difference = np.where(inside, survey - (surface + offset), np.nan)
        valid = ~np.isnan(difference)
        cell = abs(transform.a * transform.e)
        compared = int(valid.sum())
        if not compared:
            if not np.any(inside & ~np.isnan(surface)):
                raise DesignError("The design does not cover this area. Check its position on the map and its coordinate system.")
            raise DesignError("The survey has no heights in this area.")

        values = difference[valid]
        cut = values[values > tolerance]
        fill = values[values < -tolerance]
        median = float(np.median(values))

        warnings = []
        hint = _height_hint(median, undulation, survey_heights)
        if hint:
            warnings.append(hint)
        if np.count_nonzero(conflicts & inside) > 0.01 * compared:
            warnings.append('several_surfaces')
        cells = float(np.count_nonzero(inside))
        coverage = compared / (max(cells, full_area / cell) if cropped else cells)
        if coverage < 0.98:
            warnings.append('partly_covered')

        return {
            'cut': round(float(cut.sum()) * cell, 3),
            'fill': round(float(-fill.sum()) * cell, 3),
            'net': round(float(cut.sum() + fill.sum()) * cell, 3),
            'cut_area': round(len(cut) * cell, 3),
            'fill_area': round(len(fill) * cell, 3),
            'level_area': round((compared - len(cut) - len(fill)) * cell, 3),
            'area': round(full_area, 3),
            'compared_area': round(compared * cell, 3),
            'coverage': round(min(1.0, coverage), 4),
            'highest': round(float(values.max()), 3),
            'lowest': round(float(values.min()), 3),
            'median': round(median, 3),
            'cell_size': round(math.sqrt(cell), 4),
            'tolerance': tolerance,
            'undulation': round(undulation, 3),
            'source': source,
            'warnings': warnings,
            'image': _difference_image(difference, inside, transform, dem.crs, tolerance),
        }


def _sample_line(line, step):
    """
    :return (distance along the line, points), with all corners of the line kept
    """
    lengths = np.hypot(*np.diff(line, axis=0).T)
    corners = np.concatenate(([0.0], np.cumsum(lengths)))
    total = corners[-1]
    if total <= 0:
        raise DesignError("Draw a line with at least 2 different points.")
    count = int(min(PROFILE_MAX_SAMPLES, max(2, math.ceil(total / step) + 1)))
    distances = np.unique(np.concatenate((np.linspace(0, total, count), corners)))
    points = np.column_stack((np.interp(distances, corners, line[:, 0]), np.interp(distances, corners, line[:, 1])))
    return distances, points


def elevation_profile(dems, line, design=None, survey_heights='same', offset=0.0):
    """
    :param dems {'dsm': path, 'dtm': path}, one or both
    :param line longitude and latitude of the points of the line
    """
    result = {'warnings': []}
    distances = points = crs = None
    wgs84 = spatial_reference(4326)
    shift = 0.0

    for name in ('dsm', 'dtm'):
        if name not in dems:
            continue
        with _open_dem(dems[name]) as dem:
            if points is None:
                crs = spatial_reference(dem.crs.to_wkt())
                corners = transform_xy([[float(p[0]), float(p[1])] for p in line], wgs84, crs)
                if len(corners) < 2 or not np.isfinite(corners).all():
                    raise DesignError("Draw a line with at least 2 different points.")
                distances, points = _sample_line(corners, max(abs(dem.transform.a), 1e-3))
                positions = transform_xy(points, crs, wgs84)
                undulation = geoid_undulation(positions[:, 0], positions[:, 1])
                shift = undulation if survey_heights == 'gps' else 0.0
                result['distances'] = np.round(distances, 3).tolist()
                result['positions'] = np.round(positions, 8).tolist()
                result['undulation'] = round(float(undulation.mean()), 3)
                if design:
                    triangles, _, result['source'] = _design(dem, design)
            heights = np.array([np.ma.filled(v.astype(np.float64), np.nan)[0] for v in dem.sample(points, indexes=1, masked=True)])
            result[name] = _rounded(heights - shift)

    if points is None:
        raise DesignError("This survey has no elevation model.")
    if all(v is None for name in ('dsm', 'dtm') for v in result.get(name, [])):
        raise DesignError("The line is outside of the survey.")

    if design:
        heights = sample_triangles(triangles, points) + offset
        result['design'] = _rounded(heights)
        if np.isnan(heights).all():
            result['warnings'].append('design_not_here')
        else:
            survey = np.array([np.nan if v is None else v for v in result['dtm' if 'dtm' in result else 'dsm']])
            difference = survey - heights
            if not np.isnan(difference).all():
                result['median'] = round(float(np.nanmedian(difference)), 3)
                hint = _height_hint(result['median'], result['undulation'], survey_heights)
                if hint:
                    result['warnings'].append(hint)
    return result


def _rounded(values):
    return [None if np.isnan(v) else round(float(v), 3) for v in values]
