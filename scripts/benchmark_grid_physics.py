"""Reproduce hourly spread sensitivity and incremental timings without a network."""

import argparse
import json
import statistics
from time import perf_counter
from unittest.mock import patch

from src.climate import geography
from src.climate.replays import run_historical_replay
from src.fire_risk import grid_spread as grid
from src.fire_risk.grid_physics import _rates
from src.fire_risk.resolution_study import EVENTS, _read_tiles, _scenario, _tile
from src.utils.config import config

PHYSICS = dict(dynamic_moisture=True, terrain_wind=True, physical_spotting=True)


def solve(options, **kwargs):
    return grid.simulate_2d_terrain_fire_spread(**{**options, **kwargs})


def response(result):
    return {
        "cell_m": result["cell_size_m"],
        "acres": result["burned_area_acres"],
        "edge_hour": result["grid_status"]["first_boundary_hour"],
        "spots": len(result["spot_fires"]),
        "largest_jump_m": max((p["distance_m"] for p in result["spot_fires"]), default=None),
    }


def measure(options, horizons, repeats, **flags):
    times = []
    for _ in range(repeats):
        grid._FRONTIERS.clear()
        grid._TERRAIN.clear()
        _rates.cache_clear()
        start = perf_counter()
        results = [solve(options, time_hours=h, **flags) for h in horizons]
        times.append((perf_counter() - start) * 1000)
    return {
        "median_ms": round(statistics.median(times), 2),
        "resumed": [r["grid_status"]["resumed_from_hour"] for r in results],
        "last": response(results[-1]),
    }, [(r["isochrones"], r["spot_fires"], r["arrival_sample"]) for r in results]


def benchmark(native, repeats):
    report = {"sensitivity": {}, "repeats": repeats}
    bands = _read_tiles(config.data_dir)
    for event in EVENTS:
        options, bounds = _scenario(run_historical_replay(event))
        options.update(cell_size_m=120, grid_radius_cells=100, auto_expand=False, use_rust=native)
        default = solve(options)
        report["engine"] = default["engine"]
        mapped = _tile(bands, bounds, 65)
        fine = _tile(bands, bounds, 195)
        if any(t.metadata["status"] != "available" for t in (mapped, fine)):
            raise RuntimeError("Missing archived raster data")
        mapped.resample_at = lambda radius, size: fine if (radius, size) == (97, 40) else None
        small = dict(options, grid_radius_cells=32, landscape=mapped, time_hours=2)
        report["sensitivity"][event] = {
            "hours": options["time_hours"],
            "analytical": response(default),
            "analytical_physics": response(solve(options, **PHYSICS)),
            "mapped_2h": response(solve(small)),
            "mapped_2h_physics": response(solve(small, **PHYSICS)),
        }
        if event == "camp_fire_2018":
            horizons = [4, 6, 8, 10, 11]
            report["update_hours"] = horizons
            report["fresh"], reference = measure(options, horizons, repeats)
            report["incremental"], continued = measure(options, horizons, repeats, incremental=True)
            if reference != continued:
                raise AssertionError("Incremental run differed from full recomputation")
            report["mapped_fixed"], _ = measure(small, [1], repeats)
            report["mapped_adaptive"], refined = measure(small, [1], repeats, adaptive_resolution=True)
            _, fixed_fine = measure(dict(small, cell_size_m=40, grid_radius_cells=97, landscape=fine), [1], repeats)
            if refined != fixed_fine:
                raise AssertionError("Adaptive run differed from direct fine run")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", action="store_true", help="Force the Python propagation and geography kernels")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("Use at least one repeat")
    native = not args.python and hasattr(grid._rust_core, "GRID_PHYSICS")
    with patch.object(geography, "_rust_core", geography._rust_core if native else None):
        print(json.dumps(benchmark(native, args.repeats), indent=2, allow_nan=False))
