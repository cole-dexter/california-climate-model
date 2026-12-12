"""Time complete offline fire model calls with and without the optional Rust extension."""

import argparse
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import platform
import statistics
from time import perf_counter
from unittest.mock import patch

import numpy as np

from src import __version__
from src.climate import geography
from src.climate.models import AtmosphericConditions, GeographicPoint
from src.climate.replays import HISTORICAL_EVENTS
from src.fire_risk import grid_spread


def replay(event_id):
    event = HISTORICAL_EVENTS[event_id]
    schedule = [
        dict(
            hour=row["hour"],
            temperature=row["temp"],
            humidity=row["rh"],
            precipitation=row["precip"],
            wind_speed=row["wind"],
            wind_direction=row["dir"],
        )
        for row in event["hourly_weather"]
    ]
    return dict(
        ignition_point=GeographicPoint(event["latitude"], event["longitude"]),
        conditions=AtmosphericConditions(33, 12, 1013.25, 14, 45, 0, 10, 18, 7),
        wind_schedule=schedule,
        fuel_moisture_pct=5.5,
        cell_size_m=120,
        time_hours=len(schedule) - 1,
    )


def measure(solver, inputs, repeats, kind="spread"):
    """Time the complete operation, leaving output validation outside the timer."""
    samples = {"python": [], "native_enabled": []}
    engines = {}
    reference = None
    for trial in range(repeats + 1):
        for mode in list(samples) if trial % 2 == 0 else list(reversed(samples)):
            native = mode == "native_enabled"
            # The Python grid also calls a geography helper which uses Rust when installed.
            with patch.object(geography, "_rust_core", geography._rust_core if native else None):
                start = perf_counter()
                result = solver(**inputs, use_rust=native)
                elapsed_ms = (perf_counter() - start) * 1000
            if kind == "raster":
                engines[mode] = "rust" if native else "python"
                if reference is None:
                    reference = result
                np.testing.assert_array_equal(reference.vegetation, result.vegetation)
                np.testing.assert_allclose(reference.elevation, result.elevation, rtol=0, atol=1e-9)
                if trial:
                    samples[mode].append(elapsed_ms)
                continue
            if kind == "history":
                engines[mode] = "rust_pyo3_rayon" if native else "python"
            elif kind == "statewide":
                engines[mode] = result.pop("hazard_engine")
                result.pop("hazard_compute_ms")
                if native and engines[mode] != "rust-rayon":
                    raise RuntimeError("Native statewide calculation failed")
            else:
                engines[mode] = result.pop("engine")
                result.pop("compute_time_ms")
            if reference is None:
                reference = result
            elif reference != result:
                fields = [key for key in reference if reference[key] != result.get(key)]
                raise ValueError(f"Results differed for {fields}")
            if trial:
                samples[mode].append(elapsed_ms)
    medians = {mode: statistics.median(values) for mode, values in samples.items()}
    metadata = {}
    if kind == "spread":
        metadata = {
            "grid_dimension": reference["grid_dimension"],
            "duration_hours": reference["time_hours"],
            "expanded": reference["grid_status"]["expanded"],
        }
    if kind != "raster":
        encoded = json.dumps(reference, sort_keys=True, separators=(",", ":"), allow_nan=False)
        metadata["output_sha256"] = hashlib.sha256(encoded.encode()).hexdigest()
    return {
        "engine": engines,
        **metadata,
        "outputs_matched": True,
        "median_ms": {mode: round(value, 3) for mode, value in medians.items()},
        "speedup": round(medians["python"] / medians["native_enabled"], 2),
        "samples_ms": {mode: [round(ms, 3) for ms in values] for mode, values in samples.items()},
    }


def extended(site, weather, repeats):
    from src.climate.observatory import simulated_snapshot
    from src.climate.statewide import with_hazard_layers
    from src.data_ingestion.landscape import LandscapeGrid
    from src.fire_risk.backtest import run_california_wildfire_backtest
    from src.fire_risk.fire_risk_engine import FireRiskEngine

    required = ("prepare_raster", "spread_rates", "history_spread", "statewide_hazards", "MAX_IGNITIONS")
    if not all(hasattr(grid_spread._rust_core, name) for name in required):
        raise RuntimeError("The extended comparison requires ca-climate-core 0.3.0 or newer")

    heights = np.full((201, 201), 350.0)
    labels = np.full(heights.shape, "grassland", dtype=object)
    heights[::2, :] = np.nan
    labels[:, ::2] = None
    terrain = LandscapeGrid(heights, labels, {"status": "partial"})
    frame = simulated_snapshot(0.2, "heat_dome", 9, 42, 2)
    report = {}
    report["ensemble_1024"] = measure(
        grid_spread.run_monte_carlo_fire_ensemble,
        dict(ignition_point=site, base_conditions=weather, n_members=1024, time_hours=6, seed=42),
        repeats,
    )
    report["partial_raster_201"] = measure(
        lambda use_rust: grid_spread._prepare_grid(site, 100, 120, use_rust, terrain), {}, repeats, "raster"
    )
    report["statewide_hazards"] = measure(with_hazard_layers, {"frame": frame}, repeats, "statewide")
    report["statewide_hazards"]["sites"] = len(frame["points"])
    # A running service reuses the fitted models. Keep per-incident logs out of stdout JSON.
    with redirect_stdout(StringIO()):
        report["growth_backtest"] = measure(
            run_california_wildfire_backtest, {"fire_engine": FireRiskEngine()}, repeats, "history"
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7, help="Measured pairs after one warm-up pair")
    parser.add_argument(
        "--extended", action="store_true", help="Also run 1,024 members, terrain, statewide and history"
    )
    args = parser.parse_args()
    if args.repeats < 1 or not grid_spread.RUST_CORE_AVAILABLE:
        parser.error("Install ./rust_core and use a positive repeat count")
    site = GeographicPoint(34.235, -118.701)
    weather = AtmosphericConditions(33, 12, 1013.25, 14, 45, 0, 10, 18, 7)
    cases = {
        "camp_2018": (grid_spread.simulate_2d_terrain_fire_spread, replay("camp_fire_2018")),
        "woolsey_2018": (grid_spread.simulate_2d_terrain_fire_spread, replay("woolsey_fire_2018")),
        "ensemble_48": (
            grid_spread.run_monte_carlo_fire_ensemble,
            dict(ignition_point=site, base_conditions=weather, n_members=48, time_hours=6, seed=42),
        ),
        "two_ignitions": (
            grid_spread.simulate_2d_terrain_fire_spread,
            dict(
                ignition_point=site,
                conditions=weather,
                time_hours=6,
                additional_ignitions=[GeographicPoint(34.225, -118.720)],
            ),
        ),
    }
    report = {name: measure(solver, inputs, args.repeats) for name, (solver, inputs) in cases.items()}
    if args.extended:
        report.update(extended(site, weather, args.repeats))
    print(
        json.dumps(
            {
                "release": __version__,
                "python": platform.python_version(),
                "platform": platform.platform(),
                "core": grid_spread._rust_core.core_info(),
                "repeats": args.repeats,
                "cases": report,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
