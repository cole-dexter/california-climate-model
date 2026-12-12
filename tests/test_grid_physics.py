"""Offline invariants for the opt-in deterministic spread experiments."""

import numpy as np
import pytest

from src.climate.models import AtmosphericConditions, GeographicPoint
from src.data_ingestion.landscape import LandscapeGrid, load_landscape
from src.fire_risk import grid_spread as grid

SITE = GeographicPoint(34.235, -118.701)
WIND = AtmosphericConditions(33, 12, 1013.25, 20, 270, 0, 10, 18, 7)
CORE = hasattr(grid._rust_core, "GRID_PHYSICS")
ENGINES = [False, pytest.param(True, marks=pytest.mark.skipif(not CORE, reason="Requires Rust core >=0.4"))]
PHYSICS = dict(dynamic_moisture=True, terrain_wind=True, physical_spotting=True)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    grid._TERRAIN.clear()
    grid._FRONTIERS.clear()
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    for product in ("DEM", "FBFM40"):
        monkeypatch.delenv(f"LANDSCAPE_{product}_PATH", raising=False)


def tile(radius=32):
    shape = (2 * radius + 1,) * 2
    return LandscapeGrid(np.full(shape, 400.0), np.full(shape, "chaparral", object), {"status": "available"})


def solve(**kwargs):
    opts = dict(
        ignition_point=SITE, conditions=WIND, fuel_moisture_pct=4, cell_size_m=120, auto_expand=False, time_hours=2
    )
    return grid.simulate_2d_terrain_fire_spread(**{**opts, **kwargs})


def test_dead_and_live_lags_follow_previous_interval_and_assimilate_timed_dead_input():
    schedule = [
        dict(hour=1, humidity=90, precipitation=6),
        dict(hour=2, humidity=70, precipitation=0),
        dict(hour=3, humidity=8, precipitation=0, fuel_moisture_pct=8),
    ]
    opts = dict(time_hours=5, dynamic_moisture=True, wind_schedule=schedule)
    wet = solve(**opts)
    history = wet["physics"]["moisture_history"]
    dry = solve(**{**opts, "wind_schedule": None})["physics"]["moisture_history"]
    assert history[:2] == dry[:2]
    assert history[2]["dead_pct"] > 20 and history[2]["live_pct"] > history[1]["live_pct"]
    assert history[3]["dead_pct"] == 8
    assert history[4]["dead_pct"] < 8  # No permanent clamp to the last sample.
    assert solve()["physics"]["moisture_history"] == []


@pytest.mark.parametrize("native", ENGINES)
def test_local_wind_is_neutral_on_flat_land_and_reverses_on_the_same_slope(native):
    terrain = tile()
    opts = dict(landscape=terrain, use_rust=native, enable_spotting=False)
    flat = solve(**opts, terrain_wind=True)
    assert flat["isochrones"] == solve(**opts)["isochrones"]
    terrain.elevation_m += np.arange(65) * 32
    up = solve(**opts, terrain_wind=True)
    down = solve(**opts, terrain_wind=True, wind_schedule=[dict(hour=0, wind_direction=90)])
    assert up["physics"]["wind_speed_factor_min"] == 1.3
    assert down["physics"]["wind_speed_factor_max"] == 0.7
    assert up["isochrones"] != solve(**opts)["isochrones"]


@pytest.mark.parametrize("native", ENGINES)
def test_physical_flight_distances_do_not_shrink_to_fit_domain_or_cell_size(native):
    def run(size, radius, **kwargs):
        return solve(
            cell_size_m=size,
            grid_radius_cells=radius,
            landscape=tile(radius),
            time_hours=0.5,
            physical_spotting=True,
            use_rust=native,
            **kwargs,
        )

    big = run(120, 35)
    fine = run(60, 70)
    distances = [s["distance_m"] for s in big["spot_fires"]]
    assert distances == [s["distance_m"] for s in fine["spot_fires"]]
    assert 2000 < max(distances) <= 5000
    small = run(120, 4)
    assert not small["spot_fires"] and small["physics"]["spots_outside_grid"] == 3
    assert small["grid_status"]["boundary_reached"]
    assert not run(120, 4, enable_spotting=False)["physics"]["physical_spotting"]
    assert not run(120, 35, fuel_moisture_pct=13)["spot_fires"]


@pytest.mark.parametrize("native", ENGINES)
def test_incremental_uses_only_identical_history_and_respects_treatments(native):
    terrain = tile()
    terrain.elevation_m += np.sin(np.arange(65)) * 45
    opts = dict(**PHYSICS, use_rust=native, landscape=terrain, return_arrival_grid=True)
    base = solve(**opts, time_hours=1, incremental=True)
    assert base["grid_status"]["resumed_from_hour"] is None
    base["arrival_seconds"][:] = 0  # Mutating the returned array cannot mutate the saved frontier.
    updated = dict(opts, wind_schedule=[dict(hour=1, wind_speed=9, wind_direction=245)])
    continued = solve(**updated, incremental=True)
    reference = solve(**updated)
    assert continued["grid_status"]["resumed_from_hour"] == 1
    assert continued["grid_status"]["reused_cells"] == 65 * 65
    np.testing.assert_array_equal(continued["arrival_seconds"], reference["arrival_seconds"])
    for field in ("spot_fires", "physics", "isochrones", "max_flame_length_m", "max_byram_intensity_kw_m"):
        assert continued[field] == reference[field]
    changed = solve(**opts, incremental=True, time_hours=3, wind_schedule=[dict(hour=0, wind_speed=5)])
    assert changed["grid_status"]["resumed_from_hour"] is None
    blocked = solve(**opts, incremental=True, fuel_breaks=[(SITE, 80)])
    assert blocked["burned_cells"] == 0 and blocked["grid_status"]["resumed_from_hour"] is None
    assert solve(**opts, incremental=True)["burned_cells"] > 0
    terrain.vegetation[32, 32] = "nonburnable"
    blocked = solve(**opts, incremental=True)
    assert blocked["burned_cells"] == 0 and blocked["grid_status"]["reused_cells"] == 0


@pytest.mark.parametrize("native", ENGINES)
def test_incomplete_flight_budget_forces_fresh_solve(native):
    opts = dict(landscape=tile(), use_rust=native, physical_spotting=True, incremental=True)
    assert not solve(**opts, time_hours=0.1)["spot_fires"]
    result = solve(**opts, time_hours=0.5)
    assert result["grid_status"]["resumed_from_hour"] is None
    assert result["spot_fires"]


def test_adaptive_replays_resample_actual_landscape_and_match_direct_fine_run():
    point = GeographicPoint(39.8103, -121.4358)
    args = (point.latitude, point.longitude)
    coarse = load_landscape(*args, 120, 32, year=2016)
    fine = load_landscape(*args, 40, 97, year=2016)
    opts = dict(ignition_point=point, time_hours=0.5, enable_spotting=False)
    adapted = solve(**opts, landscape=coarse, adaptive_resolution=True)
    reference = solve(**opts, landscape=fine, cell_size_m=40, grid_radius_cells=97)
    assert adapted["grid_status"]["resolution_change"] == "refined"
    assert not adapted["grid_status"]["expanded"]
    assert adapted["cell_size_m"] == 40 and adapted["grid_dimension"] == 195
    assert adapted["landscape"] == fine.metadata
    assert "archived" in adapted["landscape"]["fuel_source"]
    assert adapted["isochrones"] == reference["isochrones"]
    fine.vegetation[0, 0] = None
    coarse.resample_at = lambda radius, size: fine
    refused = solve(**opts, landscape=coarse, adaptive_resolution=True)
    assert refused["grid_status"]["resolution_change"] == "landscape_limit"
    assert refused["landscape"] == coarse.metadata and refused["cell_size_m"] == 120


def test_adaptation_coarsens_once_at_cap_and_honors_expansion_opt_out():
    opts = dict(adaptive_resolution=True, cell_size_m=30, grid_radius_cells=100, time_hours=9)
    fixed = solve(**opts)
    assert fixed["cell_size_m"] == 30 and fixed["grid_status"]["boundary_reached"]
    wider = solve(**opts, auto_expand=True)
    assert wider["cell_size_m"] == 60 and wider["grid_dimension"] == 201
    assert wider["grid_status"]["resolution_change"] == "coarsened"
    assert wider["grid_status"]["expanded"] and wider["grid_status"]["initial_boundary_reached"]


@pytest.mark.skipif(not CORE, reason="Requires 0.4")
def test_native_guardrails_and_terrain_physics_parity():
    terrain = tile()
    terrain.elevation_m += np.sin(np.arange(65)) * 45
    opts = dict(**PHYSICS, landscape=terrain, time_hours=4.5, wind_schedule=[dict(hour=2, wind_direction=190)])
    py = solve(**opts, use_rust=False)
    rs = solve(**opts, use_rust=True)
    assert py.pop("engine") == "python" and rs.pop("engine") == "rust_pyo3"
    for result in (py, rs):
        result.pop("compute_time_ms")
    assert py == rs
    args = (SITE.latitude, SITE.longitude, 1, 120, 8, grid._build_spread_table(SITE, WIND, 5, 1), True)
    for invalid in (
        dict(wind_classes=(0, b"")),
        dict(wind_classes=(1, bytes([1]) * 289)),
        dict(transport=[0]),
        dict(resume=(b"", 2, -1, 0)),
    ):
        with pytest.raises(ValueError):
            grid._rust_core.spread_grid(*args, **invalid)
