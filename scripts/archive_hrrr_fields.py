"""Sample a single University of Utah HRRR-Zarr forecast onto a north-up geographic lattice."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache

import httpx
import numpy as np
from numcodecs import blosc
from scipy.ndimage import map_coordinates

from scripts.archive_weather import ZARR, grid_xy


def extract(cycle, lat, lon, side, cell):
    if cycle.tzinfo is None or cycle.minute or cycle.second or cycle.microsecond:
        raise ValueError("Provide an aware cycle on the hour")
    cycle = cycle.astimezone(timezone.utc)
    root = f"{ZARR}/{cycle:%Y%m%d}/{cycle:%Y%m%d_%H}z_fcst.zarr/"

    @lru_cache(None)
    def meta(key):
        return client.get(root + key + "/.zarray").raise_for_status().json()

    def read(key, chunk):
        m = meta(key)
        if m["order"] != "C" or m["compressor"]["id"] != "blosc":
            raise ValueError("Unknown HRRR layout")
        raw = client.get(root + key + "/" + chunk).raise_for_status().content
        return np.frombuffer(blosc.decompress(raw), dtype=m["dtype"]).reshape(m["chunks"])

    with httpx.Client(timeout=60) as client:
        base = "2m_above_ground/TMP/"
        xs, ys = [read(base + "projection_" + axis + "_coordinate", "0") for axis in "xy"]
        offset = (np.arange(side) - (side - 1) / 2) * cell / 111320
        x, y, theta = np.asarray(
            [[grid_xy(lat - j, lon + i / np.cos(np.radians(lat))) for i in offset] for j in offset]
        ).transpose(2, 0, 1)
        indices = []
        for values, axis in ((y, ys), (x, xs)):
            if values.min() < axis.min() or values.max() > axis.max() or not np.all(np.diff(axis) > 0):
                raise ValueError("Outside grid")
            indices.append(np.interp(values, axis, np.arange(len(axis))))
        starts = [int(a.min()) // 150 for a in indices]
        stops = [int(np.ceil(a.max())) // 150 + 1 for a in indices]
        coords = [a - s * 150 for a, s in zip(indices, starts)]

        def sample(var):
            key = f"{var}/{var}"
            hours = read(var + "/time", "0").astype(float)
            if not np.array_equal(hours, cycle.timestamp() / 3600 + np.arange(1, len(hours) + 1)):
                raise ValueError(f"Unexpected HRRR times {hours[:3]}")
            grid = np.concatenate(
                [
                    np.concatenate([read(key, f"0.{j}.{i}") for i in range(starts[1], stops[1])], axis=2)
                    for j in range(starts[0], stops[0])
                ],
                axis=1,
            ).astype(float)
            if grid.shape[0] != len(hours) or not np.isfinite(grid).all() or (grid <= -9990).any():
                raise ValueError("Incomplete forecast")
            return np.stack([map_coordinates(frame, coords, order=1) for frame in grid])

        with ThreadPoolExecutor(4) as pool:
            u, v, t, rh = list(
                pool.map(
                    sample,
                    ["10m_above_ground/UGRD", "10m_above_ground/VGRD", "2m_above_ground/TMP", "2m_above_ground/RH"],
                )
            )
    return dict(
        east=u * np.cos(theta) + v * np.sin(theta),
        north=v * np.cos(theta) - u * np.sin(theta),
        temperature=t - 273.15,
        humidity=rh,
        source=root,
        cycle=cycle.isoformat(),
        lat=lat,
        lon=lon,
        cell=cell,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycle", type=datetime.fromisoformat)
    parser.add_argument("lat", type=float)
    parser.add_argument("lon", type=float)
    parser.add_argument("output")
    parser.add_argument("--cell", type=int, default=120)
    parser.add_argument("--side", type=int, default=65)
    args = parser.parse_args()
    if not 3 <= args.side <= 201 or not 30 <= args.cell <= 1000:
        parser.error("Expected 3–201 cells and spacing 30–1000 m")
    np.savez_compressed(args.output, **extract(args.cycle, args.lat, args.lon, args.side, args.cell))
