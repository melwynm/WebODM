import os

import numpy as np

GEOID_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'us_nga_egm96_15.tif')


def geoid_undulation(longitudes, latitudes):
    """
    Height of the EGM96 geoid (mean sea level) above the WGS 84 ellipsoid, in meters.
    Height above sea level = ellipsoidal (GPS) height - undulation.
    """
    import rasterio
    from rasterio.windows import Window

    longitudes = np.atleast_1d(np.asarray(longitudes, dtype=np.float64))
    latitudes = np.atleast_1d(np.asarray(latitudes, dtype=np.float64))

    with rasterio.open(GEOID_PATH) as grid:
        # Values are at the centers of the cells
        cols = (longitudes - grid.transform.c) / grid.transform.a - 0.5
        cols = np.mod(cols, grid.width)
        rows = np.clip((latitudes - grid.transform.f) / grid.transform.e - 0.5, 0, grid.height - 1)

        r0 = np.minimum(np.floor(rows).astype(int), grid.height - 2)
        c0 = np.floor(cols).astype(int)
        top, bottom = int(r0.min()), int(r0.max()) + 2
        band = grid.read(1, window=Window(0, top, grid.width, bottom - top))

        r = r0 - top
        c1 = (c0 + 1) % grid.width # the grid goes around the world
        fr, fc = rows - r0, cols - c0
        return (band[r, c0] * (1 - fr) * (1 - fc) + band[r, c1] * (1 - fr) * fc +
                band[r + 1, c0] * fr * (1 - fc) + band[r + 1, c1] * fr * fc)
