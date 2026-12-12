"""Checks for exact grid aggregation across native and Python spread engines."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from rasterio.features import rasterize
from rasterio.transform import from_origin

from src.api.main import app
from src.climate.models import AtmosphericConditions, GeographicPoint
from src.data_ingestion.landscape import LandscapeGrid
from src.fire_risk import grid_spread as spread


POINT = GeographicPoint(34.1408, -118.8062)
WEATHER = AtmosphericConditions(33, 12, 1013.25, 14, 45, 0, 10, 18, 7)
ENGINES = [False, pytest.param(True, marks=pytest.mark.skipif(not spread.RUST_CORE_AVAILABLE, reason="Rust optional"))]


def _raster(feature, size=150, radius=28):
    """Reconstruct cells from the public GeoJSON, independent of internal counts."""
    dy = size / 111320
    dx = dy / np.cos(np.radians(POINT.latitude))
    transform = from_origin(
        POINT.longitude - (radius + 0.5) * dx,
        POINT.latitude + (radius + 0.5) * dy,
        dx,
        dy,
    )
    shape = (2 * radius + 1,) * 2
    if feature["geometry"] is None:
        return np.zeros(shape, dtype=bool)
    mask = rasterize([feature["geometry"]], transform=transform, out_shape=shape).astype(bool)
    assert mask.sum() == feature["properties"]["cell_count"]
    return mask


@pytest.mark.parametrize("native", ENGINES)
def test_dense_probability_contours_count_every_cell(native):
    # Several runs exceed the ~120 points in the presentation-only sample.
    mc = spread.run_monte_carlo_fire_ensemble(
        POINT, WEATHER, time_hours=12, n_members=48, seed=42, use_rust=native, auto_expand=False
    )
    contours = mc["probability_contours_geojson"]
    outer, median, core = [_raster(contours[name]) for name in ("p10_outer", "p50_median", "p90_core")]
    assert [outer.sum(), median.sum(), core.sum()] == [855, 275, 53]
    assert core[28, 28]
    assert np.all(core <= median) and np.all(median <= outer)
    samples, bins = mc["burned_area_acres_samples"], mc["burned_area_acres_histogram"]
    assert len(samples) == sum(b["count"] for b in bins) == 48
    assert np.median(samples) == pytest.approx(mc["burned_area_acres_stats"]["p50_median"], abs=0.01)
    assert bins[0]["lower_acres"] == min(samples)
    assert bins[-1]["upper_acres"] == max(samples)


@pytest.mark.parametrize("native", ENGINES)
def test_cumulative_hourly_frames_match_final_perimeter(native):
    result = spread.simulate_2d_terrain_fire_spread(
        POINT,
        WEATHER,
        time_hours=7.5,
        grid_radius_cells=28,
        use_rust=native,
        wind_schedule=[{"hour": 0, "wind_direction": 45}, {"hour": 3, "wind_direction": 270}],
    )
    frames = result["isochrones"]
    assert [frame["hour"] for frame in frames] == [1, 2, 3, 4, 5, 6, 7, 7.5]
    previous = np.zeros((57, 57), dtype=bool)
    for frame in frames:
        current = _raster(frame["geojson"])
        assert np.all(previous <= current)
        assert current.sum() * 150**2 / 4046.8564 == pytest.approx(frame["burned_acres"], abs=0.005)
        previous = current
    assert np.array_equal(previous, _raster(result["perimeter_geojson"]))
    assert frames[-1]["burned_acres"] == result["burned_area_acres"]


@pytest.mark.parametrize("native", ENGINES)
def test_mapped_barrier_and_nonburnable_ignition(native):
    fuels = np.full((17, 17), "chaparral", dtype=object)
    fuels[:, 7] = "nonburnable"
    landscape = LandscapeGrid(np.full((17, 17), 1234.0), fuels, {"status": "available"})
    result = spread.simulate_2d_terrain_fire_spread(
        POINT,
        WEATHER,
        grid_radius_cells=8,
        time_hours=12,
        use_rust=native,
        enable_spotting=False,
        landscape=landscape,
    )
    mask = _raster(result["perimeter_geojson"], radius=8)
    assert mask.sum() > 1 and not mask[:, :8].any()
    assert result["ignition_point"]["elevation_m"] == 1234.0
    fuels[8, 8] = "nonburnable"
    mc = spread.run_monte_carlo_fire_ensemble(
        POINT,
        WEATHER,
        grid_radius_cells=8,
        n_members=5,
        use_rust=native,
        landscape=landscape,
    )
    assert mc["burned_area_acres_samples"] == [0.0] * 5
    assert mc["burned_area_acres_histogram"] == [{"lower_acres": 0.0, "upper_acres": 0.0, "count": 5}]
    for contour in mc["probability_contours_geojson"].values():
        assert contour["geometry"] is None


def test_polygonization_preserves_single_cells_collinear_cells_and_holes():
    grid = spread._prepare_grid(POINT, 8, 150, False, None)
    mask = np.zeros((17, 17), dtype=bool)
    mask[8, 8] = True
    single = spread._mask_feature(mask, grid, 1, "single")
    assert np.array_equal(mask, _raster(single, radius=8))
    mask[8, 1:6] = True
    mask[1:6, 1:6] = True
    mask[3, 3] = False
    islands = spread._mask_feature(mask, grid, 2, "islands")
    assert islands["geometry"]["type"] == "MultiPolygon"
    assert np.array_equal(mask, _raster(islands, radius=8))


def test_spread_api_uses_requested_landscape_once_per_run(monkeypatch):
    from src.data_ingestion import landscape

    years = []

    def load(lat, lon, size, radius, *, year):
        years.append(year)
        return LandscapeGrid(np.full((17, 17), 555), np.full((17, 17), "grassland"), {"status": "available"})

    monkeypatch.setattr(landscape, "load_landscape", load)
    client = TestClient(app)
    payload = {
        "ignition_latitude": POINT.latitude,
        "ignition_longitude": POINT.longitude,
        "grid_radius_cells": 8,
        "use_landscape": True,
        "landscape_year": 2016,
    }
    response = client.post("/api/v1/fire-risk/monte-carlo", json={**payload, "seed": 33, "n_members": 5})
    assert response.status_code == 200
    assert len(response.json()["burned_area_acres_samples"]) == 5
    assert response.json()["seed"] == 33
    response = client.post(
        "/api/v1/fire-risk/spread-2d", json={**payload, "wind_schedule": [{"hour": 0, "wind_speed": 7}]}
    )
    assert response.status_code == 200
    assert response.json()["ignition_point"]["elevation_m"] == 555
    assert years == [2016, 2016]


@pytest.mark.skipif(not spread.RUST_CORE_AVAILABLE, reason="Rust optional")
def test_native_and_python_replay_have_identical_frames_and_spotting():
    from src.climate.replays import HISTORICAL_EVENTS

    event = HISTORICAL_EVENTS["woolsey_fire_2018"]
    point = GeographicPoint(event["latitude"], event["longitude"], event["elevation_m"])
    timeline = [
        {
            "hour": row["hour"],
            "temperature": row["temp"],
            "humidity": row["rh"],
            "wind_speed": row["wind"],
            "wind_direction": row["dir"],
            "precipitation": row["precip"],
        }
        for row in event["hourly_weather"]
    ]
    options = {
        "wind_schedule": timeline,
        "fuel_moisture_pct": 5.5,
        "time_hours": len(timeline) - 1,
        "cell_size_m": 120,
        "enable_spotting": True,
    }
    python = spread.simulate_2d_terrain_fire_spread(point, WEATHER, use_rust=False, **options)
    native = spread.simulate_2d_terrain_fire_spread(point, WEATHER, use_rust=True, **options)
    assert python["spot_fires"] and native["spot_fires"] == python["spot_fires"]
    assert python["isochrones"] == native["isochrones"]


@pytest.mark.parametrize("native", ENGINES)
def test_missing_landscape_cells_use_analytical_estimates(native):
    missing = LandscapeGrid(np.full((17, 17), np.nan), np.full((17, 17), None, dtype=object), {"status": "unavailable"})
    options = {"grid_radius_cells": 8, "time_hours": 4, "use_rust": native}
    reference = spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, **options)
    result = spread.simulate_2d_terrain_fire_spread(POINT, WEATHER, landscape=missing, **options)
    assert result["landscape"]["status"] == "unavailable"
    assert result["isochrones"] == reference["isochrones"]
