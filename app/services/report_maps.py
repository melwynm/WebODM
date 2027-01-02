"""
Map pictures for the PDF reports. Files are read at the size of the picture,
so the memory used does not depend on the size of the orthophoto.
"""
import json
import logging
import math
import os

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import ColorInterp, Resampling
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform as transform_points, transform_geom
from rasterio.windows import Window, from_bounds

logger = logging.getLogger('app.logger')

MAP_LONG_SIDE = 1700
PAPER = (255, 255, 255)

ELEVATION_RAMP = ((38, 84, 124), (72, 149, 139), (173, 203, 128), (240, 214, 130), (196, 122, 72), (122, 62, 48))
THERMAL_RAMP = ((20, 11, 52), (89, 21, 110), (169, 46, 94), (229, 92, 48), (251, 164, 10), (246, 231, 120))


class ReportMap:
    """A picture and the position of its pixels on the ground"""

    def __init__(self, rgb, transform, crs, value_range=None, ramp=None):
        self.rgb = rgb
        self.transform = transform
        self.crs = crs
        self.value_range = value_range
        self.ramp = ramp

    @property
    def height(self):
        return self.rgb.shape[0]

    @property
    def width(self):
        return self.rgb.shape[1]

    @property
    def image(self):
        return Image.fromarray(self.rgb, 'RGB')

    def fractions(self, points):
        """Longitude and latitude to a position in the picture, (0, 0) is the top left corner and (1, 1) the bottom right"""
        xs, ys = transform_points('EPSG:4326', self.crs, [p[0] for p in points], [p[1] for p in points])
        inverse = ~self.transform
        result = []
        for x, y in zip(xs, ys):
            col, row = inverse * (x, y)
            result.append((col / self.width, row / self.height))
        return result

    def width_meters(self):
        """Width of the picture on the ground, None if it is not known"""
        units = abs(self.transform.a) * self.width
        if self.crs.is_projected:
            # Web Mercator stretches distances away from the equator
            if self.crs.to_epsg() == 3857:
                middle = self.transform * (self.width / 2, self.height / 2)
                _, lat = transform_points(self.crs, 'EPSG:4326', [middle[0]], [middle[1]])
                return units * math.cos(math.radians(lat[0]))
            return units * self.crs.linear_units_factor[1]
        if self.crs.is_geographic:
            lat = (self.transform * (0, self.height / 2))[1]
            return units * 111320 * math.cos(math.radians(lat))
        return None


def _band_indexes(ds):
    colors = list(ds.colorinterp)
    rgb = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
    if all(c in colors for c in rgb):
        return [colors.index(c) + 1 for c in rgb]
    data_bands = [i + 1 for i, c in enumerate(colors) if c != ColorInterp.alpha]
    return data_bands[:3] if len(data_bands) >= 3 else data_bands[:1]


def _apply_ramp(values, ramp):
    stops = np.linspace(0, 1, len(ramp))
    return np.stack([np.interp(values, stops, [color[i] for color in ramp]) for i in range(3)], axis=-1)


def _hillshade(values, valid, pixel_size):
    filled = np.where(valid, values, np.mean(values[valid]))
    dy, dx = np.gradient(filled, pixel_size)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(dy, -dx)
    altitude, azimuth = math.radians(45), math.radians(135)
    shade = (math.sin(altitude) * np.cos(slope) +
             math.cos(altitude) * np.sin(slope) * np.cos(azimuth - aspect))
    return np.clip(shade, 0, 1)


def render_map(path, crop=None, long_side=MAP_LONG_SIDE, ramp=ELEVATION_RAMP, hillshade=True):
    """
    Picture of a georeferenced raster, or None when there is nothing to show.
    Color files are shown as they are; files with one band use the color ramp.
    :param crop: GeoJSON geometry in longitude and latitude, what is outside is not shown
    """
    with rasterio.open(path) as ds:
        if ds.crs is None:
            return None

        window = Window(0, 0, ds.width, ds.height)
        crop_geom = None
        if crop:
            crop_geom = transform_geom('EPSG:4326', ds.crs, crop)
            bounds = rasterio.features.bounds(crop_geom)
            try:
                window = from_bounds(*bounds, transform=ds.transform).intersection(window)
            except rasterio.errors.WindowError:
                return None
            window = window.round_offsets().round_lengths(op='ceil')

        scale = min(1.0, long_side / max(window.width, window.height))
        width, height = max(1, round(window.width * scale)), max(1, round(window.height * scale))
        if window.width < 1 or window.height < 1:
            return None

        indexes = _band_indexes(ds)
        data = ds.read(indexes, window=window, out_shape=(len(indexes), height, width),
                       resampling=Resampling.average).astype(np.float32)
        valid = ds.dataset_mask(window=window, out_shape=(height, width)) > 0
        if len(indexes) == 3 and valid.all():
            # No transparency in the file: the empty part is black
            valid = data.max(axis=0) > 0
        valid &= np.isfinite(data).all(axis=0)

        transform = ds.window_transform(window) * Affine.scale(window.width / width, window.height / height)
        if crop_geom is not None:
            valid &= geometry_mask([crop_geom], (height, width), transform, invert=True)
        if not valid.any():
            return None

        value_range = None
        if len(indexes) == 3:
            if ds.dtypes[indexes[0] - 1] != 'uint8':
                low, high = np.percentile(data[:, valid], (2, 98))
                data = (data - low) / max(high - low, 1e-9) * 255
            rgb = np.moveaxis(data, 0, -1)
        else:
            low, high = (float(v) for v in np.percentile(data[0][valid], (1, 99)))
            value_range = (low, high)
            rgb = _apply_ramp(np.clip((data[0] - low) / max(high - low, 1e-9), 0, 1), ramp)
            if hillshade and min(height, width) > 1:
                pixel_size = abs(transform.a)
                if ds.crs.is_geographic:
                    pixel_size *= 111320
                shade = _hillshade(data[0], valid, pixel_size)
                rgb = rgb * (0.45 + 0.75 * shade[..., None])

        rgb = np.where(valid[..., None], np.clip(rgb, 0, 255), PAPER).astype(np.uint8)

        # Leave out the empty margins
        rows, cols = np.flatnonzero(valid.any(axis=1)), np.flatnonzero(valid.any(axis=0))
        margin = max(2, round(max(width, height) * 0.01))
        top, bottom = max(0, rows[0] - margin), min(height, rows[-1] + margin + 1)
        left, right = max(0, cols[0] - margin), min(width, cols[-1] + margin + 1)
        rgb = np.ascontiguousarray(rgb[top:bottom, left:right])
        transform = transform * Affine.translation(int(left), int(top))

        return ReportMap(rgb, transform, ds.crs, value_range, ramp if value_range else None)


def overlay_raster(report_map, path, opacity=0.9):
    """The same map, faded, with a red, green, blue and alpha raster drawn on it"""
    with rasterio.open(path) as ds:
        with WarpedVRT(ds, crs=report_map.crs, transform=report_map.transform,
                       width=report_map.width, height=report_map.height,
                       resampling=Resampling.average) as vrt:
            rgba = vrt.read(indexes=(1, 2, 3, 4)).astype(np.float32)

    base = report_map.rgb.astype(np.float32)
    gray = base.mean(axis=-1, keepdims=True)
    base = gray * 0.55 + 255 * 0.45
    alpha = rgba[3][..., None] / 255 * opacity
    rgb = base * (1 - alpha) + np.moveaxis(rgba[:3], 0, -1) * alpha
    return ReportMap(np.clip(rgb, 0, 255).astype(np.uint8), report_map.transform, report_map.crs)


def task_map(task, asset, **kwargs):
    """Map of a file of a task, None when the file is missing or cannot be read"""
    if asset not in (task.available_assets or []):
        return None
    try:
        path = task.get_asset_download_path(asset)
        if not os.path.isfile(path):
            return None
        crop = None
        if task.crop is not None:
            crop = json.loads(task.crop.geojson)
        return render_map(path, crop=crop, **kwargs)
    except Exception as e:
        # One damaged file must not prevent the whole report
        logger.warning("Cannot draw {} of task {} in the report: {}".format(asset, task.id, e))
        return None
