"""Estimate relative vegetation stress from QA-masked, matched-season NDVI rasters."""

import argparse
from contextlib import ExitStack

import numpy as np
import rasterio


def stress(current, low, high):
    """One minus vegetation condition index. Mask flat ranges and missing data."""
    values = np.broadcast_arrays(current, low, high)
    good = np.logical_and.reduce([np.isfinite(v) & (v >= -1) & (v <= 1) for v in values])
    good &= high - low >= 0.05
    result = np.full(values[0].shape, np.nan)
    np.divide(high - current, high - low, where=good, out=result)
    return np.clip(result, 0, 1)


def build(inputs, output):
    with ExitStack() as ctx:
        rasters = [ctx.enter_context(rasterio.open(path)) for path in inputs]
        a = rasters[0]
        if not a.crs or any(
            r.crs != a.crs or r.shape != a.shape or r.transform != a.transform or r.count != 1 for r in rasters
        ):
            raise ValueError("Use registered, single-band NDVI rasters")
        with rasterio.open(
            output,
            "w",
            driver="GTiff",
            width=a.width,
            height=a.height,
            count=1,
            crs=a.crs,
            transform=a.transform,
            dtype="float32",
            nodata=np.nan,
            compress="deflate",
        ) as out:
            for _, win in a.block_windows(1):
                data = [r.read(1, window=win, masked=True).astype(float).filled(np.nan) for r in rasters]
                out.write(stress(*data).astype("float32"), 1, window=win)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("rasters", nargs=3, help="current then historical minimum and maximum")
    p.add_argument("output")
    args = p.parse_args()
    build(args.rasters, args.output)
