"""Regression checks for bounded 2D spread reruns, observations and treatments."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.climate.models import AtmosphericConditions, GeographicPoint
from src.climate.replays import HISTORICAL_EVENTS
from src.data_ingestion import landscape
from src.fire_risk import grid_spread as spread


ROUTE = "/api/v1/fire-risk/spread-2d"
WEATHER = AtmosphericConditions(33, 12, 1013.25, 14, 45, 0, 10, 18, 7)
POINT = GeographicPoint(34.235, -118.701)
ENGINES = [False, pytest.param(True, marks=pytest.mark.skipif(not spread.RUST_CORE_AVAILABLE, reason="Rust optional"))]


def _replay(event_id):
    event = HISTORICAL_EVENTS[event_id]
    schedule = [
        {
            "hour": row["hour"],
            "temperature": row["temp"],
            "humidity": row["rh"],
            "precipitation": row["precip"],
            "wind_speed": row["wind"],
            "wind_direction": row["dir"],
        }
        for row in event["hourly_weather"]
    ]
    return {
        "ignition_point": GeographicPoint(event["latitude"], event["longitude"]),
        "conditions": WEATHER,
        "wind_schedule": schedule,
        "fuel_moisture_pct": 5.5,
        "cell_size_m": 120,
        "time_hours": len(schedule) - 1,
    }


@pytest.mark.parametrize("native", ENGINES)
@pytest.mark.parametrize(
    "event_id,first_edge,radius,fixed_acres,expanded_acres",
    [("camp_fire_2018", 11, 64, 2145.67, 2159.90), ("woolsey_fire_2018", 4, 100, 1679.53, 3942.62)],
)
def test_replay_growth_matches_one_full_run_and_preserves_weather(
    event_id, first_edge, radius, fixed_acres, expanded_acres, native
):
    options = _replay(event_id)
    fixed = spread.simulate_2d_terrain_fire_spread(**options, auto_expand=False, use_rust=native)
    grown = spread.simulate_2d_terrain_fire_spread(**options, use_rust=native)
    reference = spread.simulate_2d_terrain_fire_spread(
        **options, grid_radius_cells=radius, auto_expand=False, use_rust=False
    )
    assert fixed["grid_status"]["stop_reason"] == "disabled"
    assert fixed["grid_status"]["first_boundary_hour"] == first_edge
    assert all(frame["boundary_reached"] == (frame["hour"] >= first_edge) for frame in fixed["isochrones"])
    assert fixed["burned_area_acres"] == fixed_acres
    assert grown["burned_area_acres"] == expanded_acres
    status = grown["grid_status"]
    assert status["initial_radius_cells"] == 32 and status["final_radius_cells"] == radius
    assert status["expanded"] and status["at_cap"] == (radius == 100)
    assert status["initial_boundary_hour"] == first_edge and status["first_boundary_hour"] is None
    assert not status["boundary_reached"] and status["stop_reason"] == "contained"
    assert grown["isochrones"] == reference["isochrones"]
    assert grown["spot_fires"] == reference["spot_fires"]
    if event_id == "camp_fire_2018":
        # Growth alone does not resolve the early underprediction at the first VIIRS pass.
        assert grown["isochrones"][5]["burned_acres"] == fixed["isochrones"][5]["burned_acres"] == 967.86


def test_short_run_stays_small_and_clipping_at_cap_is_explicit():
    small = spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, time_hours=0.5)
    assert small["grid_dimension"] == 65 and not small["grid_status"]["expanded"]
    capped = spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, time_hours=9, cell_size_m=30, grid_radius_cells=100)
    status = capped["grid_status"]
    assert status["at_cap"] and status["boundary_reached"] and status["stop_reason"] == "radius_cap"
    assert capped["isochrones"][-1]["boundary_reached"]


@pytest.mark.parametrize("event_id", ["camp_fire_2018", "woolsey_fire_2018"])
def test_clipped_archived_data_never_replaced_by_synthetic_extension(monkeypatch, event_id):
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    for key in ("DEM", "FBFM40"):
        monkeypatch.delenv(f"LANDSCAPE_{key}_PATH", raising=False)
    options = _replay(event_id)
    site = options["ignition_point"]
    tile = landscape.load_landscape(site.latitude, site.longitude, 120, 32, year=2016)
    result = spread.simulate_2d_terrain_fire_spread(**options, landscape=tile)
    assert result["landscape"]["status"] == "available"
    assert "2016" in result["landscape"]["fuel_source"]
    assert result["grid_dimension"] == 65
    assert result["grid_status"]["first_boundary_hour"] == 3
    assert result["grid_status"]["stop_reason"] == "landscape_limit"


@pytest.mark.parametrize("missing", [None, "DEM", "FBFM40"])
def test_mapped_retry_requires_complete_wider_coverage(monkeypatch, missing):
    requests = []

    def load(product, year, bounds, n):
        requests.append((product, year, n))
        values = np.full((n, n), 147.0 if product == "FBFM40" else 500.0)
        if n == 201 and product == missing:
            values[0, 0] = np.nan
        return values, f"local {product} {year}"

    monkeypatch.setattr(landscape, "_load", load)
    tile = landscape.load_landscape(POINT.latitude, POINT.longitude, 120, 8, year=2016)
    result = spread.simulate_2d_terrain_fire_spread(
        POINT, WEATHER, time_hours=4, cell_size_m=120, grid_radius_cells=8, landscape=tile
    )
    assert result["grid_dimension"] == (17 if missing else 201)
    assert result["grid_status"]["stop_reason"] == ("landscape_limit" if missing else "contained")
    assert sorted(requests) == [(p, 2016, n) for p in ["DEM", "FBFM40"] for n in [17, 201]]


def test_simultaneous_hotspots_are_deduplicated_and_never_snapped_to_an_edge():
    client = TestClient(app)
    base = {"latitude": POINT.latitude, "longitude": POINT.longitude}
    other = {**base, "latitude": POINT.latitude + 12 * 120 / 111320}
    payload = {
        "ignition_latitude": POINT.latitude,
        "ignition_longitude": POINT.longitude,
        "grid_radius_cells": 8,
        "time_hours": 0.5,
        "cell_size_m": 120,
        "additional_ignitions": [base, other, other],
    }
    fixed = client.post(ROUTE, json={**payload, "auto_expand": False}).json()
    assert fixed["grid_status"]["ignitions_outside_grid"] == 2
    assert fixed["grid_status"]["ignitions_used"] == 1
    grown = client.post(ROUTE, json=payload).json()
    status = grown["grid_status"]
    assert grown["engine"] == ("rust_pyo3" if hasattr(spread._rust_core, "MAX_IGNITIONS") else "python")
    assert status["expanded"]
    assert status["ignitions_used"] == 2 and status["ignitions_duplicate"] == 2
    assert status["ignitions_outside_grid"] == 0
    assert sum(p["arrival_hours"] == 0 for p in grown["arrival_sample"]) == 2
    treated = client.post(ROUTE, json={**payload, "fuel_breaks": [{**base, "radius_m": 60}]}).json()
    status = treated["grid_status"]
    assert status["ignitions_used"] == 1 and status["ignitions_nonburnable"] == 1
    assert status["treated_cells"] == 1 and treated["burned_cells"] > 0
    assert client.post(ROUTE, json={**payload, "additional_ignitions": [base] * 129}).status_code == 422
    assert client.post(ROUTE, json={**payload, "fuel_breaks": [{**base, "radius_m": -1}]}).status_code == 422


@pytest.mark.parametrize("native", ENGINES)
def test_treatment_is_applied_before_spread_and_does_not_change_source_rasters(native):
    tile = landscape.LandscapeGrid(np.full((17, 17), 150.0), np.full((17, 17), "grassland"), {"status": "available"})
    options = {"grid_radius_cells": 8, "landscape": tile, "time_hours": 2, "use_rust": native}
    result = spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, **options, fuel_breaks=[(POINT, 151)])
    assert result["grid_status"]["treated_cells"] == 5
    assert result["grid_status"]["ignitions_used"] == 0
    assert result["burned_cells"] == 0 and result["perimeter_geojson"]["geometry"] is None
    assert (tile.vegetation == "grassland").all()
    assert spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, **options)["burned_cells"] > 1


@pytest.mark.parametrize("native", ENGINES)
def test_ensemble_expansion_reuses_exact_members_and_only_reports_final_grid(native):
    options = {"n_members": 7, "time_hours": 3, "seed": 171}
    expanded = spread.run_monte_carlo_fire_ensemble(POINT, WEATHER, grid_radius_cells=8, use_rust=native, **options)
    reference = spread.run_monte_carlo_fire_ensemble(
        POINT, WEATHER, grid_radius_cells=60, use_rust=False, auto_expand=False, **options
    )
    status = expanded["grid_status"]
    assert expanded["grid_dimension"] == 121
    assert status["expanded"] and status["at_cap"] and status["initial_boundary_reached"]
    assert status["first_boundary_hour"] is None and not status["boundary_reached"]
    assert status["stop_reason"] == "contained" and expanded["seed"] == 171
    for field in (
        "burned_area_acres_stats",
        "burned_area_acres_samples",
        "burned_area_acres_histogram",
        "probability_contours_geojson",
    ):
        assert expanded[field] == reference[field]


def test_ensemble_api_allows_fixed_grids_and_reports_residual_clipping():
    client = TestClient(app)
    route = "/api/v1/fire-risk/monte-carlo"
    request = {
        "ignition_latitude": POINT.latitude,
        "ignition_longitude": POINT.longitude,
        "time_hours": 10,
        "cell_size_m": 70,
        "grid_radius_cells": 8,
        "n_members": 7,
        "seed": 171,
    }
    fixed = client.post(route, json={**request, "auto_expand": False}).json()
    assert fixed["grid_dimension"] == 17 and fixed["grid_status"]["stop_reason"] == "disabled"
    grown = client.post(route, json=request).json()
    status = grown["grid_status"]
    assert status["max_radius_cells"] == status["final_radius_cells"] == 60
    assert status["expanded"] and status["boundary_reached"] and status["stop_reason"] == "radius_cap"
    assert grown["burned_area_acres_stats"]["mean"] > fixed["burned_area_acres_stats"]["mean"]
    small = client.post(route, json={**request, "time_hours": 0.5, "cell_size_m": 150}).json()
    assert small["grid_dimension"] == 17 and not small["grid_status"]["initial_boundary_reached"]


@pytest.mark.parametrize("missing", [True, False])
def test_ensemble_mapped_rerun_preserves_original_tile_on_missing_data(missing):
    def tile(radius):
        n = 2 * radius + 1
        dem = np.full((n, n), 350.0)
        if missing and radius == 60:
            dem[0, 0] = np.nan
        return landscape.LandscapeGrid(dem, np.full((n, n), "grassland"), {"status": "available", "width": n}, tile)

    options = {"grid_radius_cells": 8, "n_members": 5, "time_hours": 3, "landscape": tile(8)}
    result = spread.run_monte_carlo_fire_ensemble(POINT, WEATHER, **options)
    assert result["grid_status"]["initial_boundary_reached"]
    assert result["grid_status"]["expanded"] is not missing
    assert result["grid_dimension"] == result["landscape"]["width"] == (17 if missing else 121)
    if missing:
        fixed = spread.run_monte_carlo_fire_ensemble(POINT, WEATHER, **options, auto_expand=False)
        assert result["grid_status"]["stop_reason"] == "landscape_limit"
        assert result["burned_area_acres_samples"] == fixed["burned_area_acres_samples"]


def test_grid_reuses_rates_and_skips_unused_ellipse_polygons(monkeypatch):
    from src.fire_risk import fire_indices

    def unused_polygon(*args, **kwargs):
        pytest.fail("Intermediate grid rates should never require an ellipse polygon")

    original = spread._build_spread_table
    calls = []

    def recording_table(point, *args):
        calls.append(point)
        return original(point, *args)

    monkeypatch.setattr(fire_indices, "_build_elliptical_perimeter_geojson", unused_polygon)
    monkeypatch.setattr(spread, "_build_spread_table", recording_table)
    result = spread.simulate_2d_terrain_fire_spread(**_replay("woolsey_fire_2018"))
    assert result["grid_status"]["expanded"] and len(calls) == 1
    assert result["perimeter_geojson"]["geometry"] is not None
    spread.run_monte_carlo_fire_ensemble(POINT, WEATHER, time_hours=1, n_members=3, use_rust=False)
    assert len(calls) == 4
    fire_indices.simulate_multi_hour_fire_spread(POINT, [WEATHER, WEATHER], "grassland")
