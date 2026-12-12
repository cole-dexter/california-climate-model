"""Regression checks for 2.8 multi-source propagation and bounded ensemble reductions."""

from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.climate.models import AtmosphericConditions, GeographicPoint
from src.data_ingestion.landscape import LandscapeGrid
from src.fire_risk import grid_spread as solver

native = pytest.mark.skipif(not hasattr(solver._rust_core, "MAX_IGNITIONS"), reason="Requires 0.3 native core")
SITE = GeographicPoint(34.235, -118.701)
WEATHER = AtmosphericConditions(33, 12, 1013.25, 14, 45, 0, 10, 18, 7)
EAST = GeographicPoint(34.235, -118.691)
SOUTH = GeographicPoint(34.225, -118.701)
FAR = GeographicPoint(35.225, -118.701)


def compare(function, **kwargs):
    expected = function(SITE, WEATHER, use_rust=False, **kwargs)
    result = function(SITE, WEATHER, use_rust=True, **kwargs)
    assert expected.pop("engine") == "python"
    assert result.pop("engine").startswith("rust_")
    for item in (expected, result):
        item.pop("compute_time_ms")
    assert result == expected
    return result


@native
@pytest.mark.parametrize("spotting", [True, False])
def test_many_ignitions_share_arrivals_spots_and_treatment(spotting):
    result = compare(
        solver.simulate_2d_terrain_fire_spread,
        time_hours=4.5,
        grid_radius_cells=8,
        cell_size_m=120,
        fuel_breaks=[(SITE, 160)],
        additional_ignitions=[SOUTH, EAST, SOUTH, SITE, FAR],
        wind_schedule=[{"hour": 2, "wind_direction": 213.75}],
        enable_spotting=spotting,
    )
    status = result["grid_status"]
    assert status["expanded"] and status["at_cap"]
    assert status["ignitions_used"] == 2 and status["ignitions_outside_grid"] == 1
    assert status["ignitions_duplicate"] == 2 and status["ignitions_nonburnable"] == 1
    assert bool(result["spot_fires"]) == spotting


@native
def test_mapped_multi_start_respects_nonburnable_cells_and_source_order():
    fuels = np.full((33, 33), "grassland", dtype=object)
    fuels[16, :] = "nonburnable"
    options = dict(
        time_hours=2.5,
        grid_radius_cells=16,
        cell_size_m=120,
        enable_spotting=False,
        landscape=LandscapeGrid(np.full((33, 33), 500.0), fuels, {"status": "available"}),
    )
    blocked = compare(solver.simulate_2d_terrain_fire_spread, additional_ignitions=[EAST], **options)
    assert blocked["burned_cells"] == 0 and blocked["grid_status"]["ignitions_nonburnable"] == 2
    result = compare(solver.simulate_2d_terrain_fire_spread, additional_ignitions=[EAST, SOUTH], **options)
    assert result["grid_status"]["ignitions_used"] == 1
    assert all(sample["lat"] < SITE.latitude for sample in result["arrival_sample"])


def test_pre_03_extension_cannot_drop_additional_starts(monkeypatch):
    monkeypatch.setattr(solver, "_rust_core", SimpleNamespace())
    monkeypatch.setattr(solver, "RUST_CORE_AVAILABLE", True)
    result = solver.simulate_2d_terrain_fire_spread(SITE, WEATHER, additional_ignitions=[EAST], time_hours=0.5)
    assert result["engine"] == "python" and result["grid_status"]["ignitions_used"] == 2


@native
def test_native_validates_start_indices_packed_buffers_and_limits():
    core = solver._rust_core
    table = solver._build_spread_table(SITE, WEATHER, 5.5, 1)
    args = (SITE.latitude, SITE.longitude, 1, 120, 8)
    for starts in [[(16, 17)], [(17, 0)], [(0, 0)] * 130]:
        with pytest.raises(ValueError, match="start cells"):
            core.spread_grid(*args, table, False, starts=starts)
    for z, ids in [(bytes(8), bytes(289)), (bytes(289 * 8), bytes([255]) * 289)]:
        with pytest.raises(ValueError, match="landscape"):
            core.spread_grid(*args, table, False, (z, ids))
    # A duplicate start never enters the shared priority queue twice.
    one = core.spread_grid(*args, table, True, starts=[(3, 3)])
    assert core.spread_grid(*args, table, True, starts=[(3, 3)] * 129) == one
    assert not any(np.isfinite(core.spread_grid(*args, table, True, starts=[])["arrival"]))
    with pytest.raises(ValueError, match="1024"):
        core.ensemble_grid(*args, [table] * 1025)


@native
def test_1024_member_order_contours_and_reproducibility():
    kwargs = dict(time_hours=1.5, n_members=1024, seed=23456, grid_radius_cells=12, auto_expand=False)
    result = compare(solver.run_monte_carlo_fire_ensemble, **kwargs)
    areas = result["burned_area_acres_samples"]
    assert len(areas) == 1024 and len(set(areas)) > 3
    assert sum(bin["count"] for bin in result["burned_area_acres_histogram"]) == 1024
    small = solver.run_monte_carlo_fire_ensemble(SITE, WEATHER, **{**kwargs, "n_members": 48})
    assert small["burned_area_acres_samples"] == areas[:48]


@native
def test_parallel_probe_only_discards_grid_when_expansion_is_needed():
    core = solver._rust_core
    table = solver._build_spread_table(SITE, WEATHER, 5.5, 3)
    args = (SITE.latitude, SITE.longitude, 3, 120, 8)
    quiet = [(0, 1, 0, 0, 0, 0)] * 6
    tables = [quiet] * 100
    counts, totals = core.ensemble_grid(*args, tables, probe=True)
    assert sum(counts) == 100 and totals == [1] * 100
    tables[-1] = table
    assert core.ensemble_grid(*args, tables, probe=True) is None
    counts, totals = core.ensemble_grid(*args, tables)
    assert sum(counts) == sum(totals) and totals[:-1] == [1] * 99 and totals[-1] > 1


def test_ensemble_api_supports_large_runs_with_bounded_inputs():
    payload = dict(
        ignition_latitude=SITE.latitude,
        ignition_longitude=SITE.longitude,
        n_members=1024,
        time_hours=0.5,
        grid_radius_cells=8,
        auto_expand=False,
    )
    client = TestClient(app)
    url = "/api/v1/fire-risk/monte-carlo"
    result = client.post(url, json=payload)
    assert result.status_code == 200 and len(result.json()["burned_area_acres_samples"]) == 1024
    for n in (4, 1025):
        assert client.post(url, json={**payload, "n_members": n}).status_code == 422
    with pytest.raises(ValueError):
        solver.run_monte_carlo_fire_ensemble(SITE, WEATHER, n_members=1025)
    with pytest.raises(ValueError):
        solver.simulate_2d_terrain_fire_spread(SITE, WEATHER, additional_ignitions=[EAST] * 129)
