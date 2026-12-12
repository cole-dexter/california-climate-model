"""Statewide hazard dispatch, missing-data and Rust/Python agreement tests."""

from itertools import product

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import climate
from src.climate import statewide
from src.climate.observatory import simulated_snapshot
from src.data_ingestion import forecast_grid

app = FastAPI()
app.include_router(climate.router, prefix="/api/v1/climate")
client = TestClient(app)
URL = "/api/v1/climate/statewide-snapshot"


@pytest.mark.parametrize(
    "weather,expected",
    [
        ((35.0, 60.0, 4.0), (14.32, 89.96, 45.05, 28.49, 35.0)),
        ((-7.0, 93.0, 12.0), (9.94, 3.04, -7.0, -7.64, -17.07)),
        ((36.0, 8.0, 12.0), (79.03, 655.86, 36.0, 15.28, 36.0)),
        ((28.0, 92.0, 1.0), (1.32, 3.02, 34.461, 26.93, 28.0)),
        ((50.01, 35.0, 5.0), (24.49, 401.13, 50.01, 35.17, 50.01)),
    ],
)
def test_reference_values(weather, expected):
    assert statewide._layers(statewide._reference(weather)) == dict(zip(statewide.FIELDS, expected))


@pytest.mark.parametrize(
    "scenario,month,hour", [("heat_dome", 9, 2), ("atmospheric_river", 1, 14), ("santa_ana", 10, 24)]
)
def test_api_enriches_the_exact_same_frame_without_changing_existing_fields(scenario, month, hour):
    params = {"resolution": 0.4, "scenario": scenario, "month": month, "seed": 42, "hour": hour}
    original = simulated_snapshot(**params)
    fallback = client.get(URL, params={**params, "use_rust": False}).json()
    actual = client.get(URL, params=params).json()
    assert fallback["hazard_engine"] == "python"
    assert actual["hazard_engine"] == ("rust-rayon" if statewide._native is not None else "python")
    assert actual["hazard_compute_ms"] >= 0
    assert actual["hazard_fields"] == list(statewide.FIELDS)
    assert actual["points"] == fallback["points"]
    assert len(actual["points"]) == original["total_points"]
    for key, value in original.items():
        if key != "points":
            assert actual[key] == value
    for raw, enriched in zip(original["points"], actual["points"]):
        assert all(enriched[k] == v for k, v in raw.items())
        assert all(enriched[k] is not None for k in statewide.FIELDS)


def test_point_and_map_agree_without_using_rounded_vpd_to_calculate_hdw():
    params = {"scenario": "santa_ana", "month": 10, "hour": 0, "seed": 27}
    point = client.get(URL, params={**params, "resolution": 0.5}).json()["points"][0]
    point_url = f"/api/v1/climate/timeline/{point['lat']}/{point['lon']}"
    first = client.get(point_url, params=params).json()["timeline"][0]
    assert point["fosberg_ffwi"] == first["fosberg_ffwi"]
    row = statewide._weather(point)
    assert point["hdw_index"] == round(statewide._reference(row)[1], 2)


def test_live_partial_input_keeps_time_and_missing_optional_fields(monkeypatch):
    raw = {
        "status": "partial",
        "source": "Open-Meteo hourly forecast",
        "fetched_at": "2025-11-02T08:15:00+00:00",
        "timestamp": "2025-11-02T01:00:00-08:00",
        "hour": 1,
        "expected_points": 3,
        "total_points": 1,
        "points": [
            {
                "temperature_c": 0,
                "humidity_pct": 100,
                "wind_speed_ms": 0,
                "snow_depth_m": None,
                "soil_moisture_m3_m3": None,
            }
        ],
    }
    monkeypatch.setattr(climate, "simulated_snapshot", lambda *a: pytest.fail("simulation cannot fill a live gap"))
    monkeypatch.setattr(forecast_grid, "live_snapshot", lambda hour: raw)
    report = client.get(URL, params={"live": True, "hour": 1}).json()
    assert all(report[k] == v for k, v in raw.items() if k != "points")
    point = report["points"][0]
    assert point["snow_depth_m"] is None and point["soil_moisture_m3_m3"] is None
    assert point["hdw_index"] == 0 and point["heat_exposure_c"] == 0
    assert "hdw_index" not in raw["points"][0]  # do not change the cached input


def test_live_outage_skips_the_kernel_and_never_uses_simulated_cells(monkeypatch):
    def unexpected(*args):
        pytest.fail("unexpected weather computation")

    monkeypatch.setattr(climate, "simulated_snapshot", unexpected)
    monkeypatch.setattr(statewide, "_native", unexpected)
    raw = {"status": "unavailable", "fetched_at": None, "points": [], "expected_points": 72, "total_points": 0}
    monkeypatch.setattr(forecast_grid, "live_snapshot", lambda hour: raw)
    response = client.get(URL, params={"live": True}).json()
    assert all(response[k] == value for k, value in raw.items())
    assert response["hazard_engine"] == "unavailable"
    assert response["hazard_compute_ms"] == 0


def test_missing_cells_do_not_shift_surrounding_readings():
    good = {"temperature_c": 35, "humidity_pct": 60, "wind_speed_ms": 4}
    rows = [good, {"temperature_c": 0}, {**good, "wind_speed_ms": None}, {**good, "temperature_c": -7}]
    for native in (False, True):
        out = statewide.with_hazard_layers({"status": "partial", "points": rows}, native)["points"]
        assert out[0]["heat_exposure_c"] == 45.05
        assert all(out[i][k] is None for i in (1, 2) for k in statewide.FIELDS)
        assert out[3]["heat_exposure_c"] == -7


def test_dispatch_uses_one_batch_and_supports_disabled_old_or_incompatible_extensions(monkeypatch):
    weather = [(33.0, 12.0, 10.0), (15.0, 90.0, 2.0)]
    calls = []

    def extension(rows):
        calls.append(rows)
        return [statewide._reference(row) for row in rows]

    monkeypatch.setattr(statewide, "_native", extension)
    expected = statewide._compute(weather, use_rust=False)
    assert not calls
    output, engine = statewide._compute(weather, use_rust=True)
    assert engine == "rust-rayon" and output == expected[0] and calls == [weather]

    def incompatible(rows):
        raise TypeError("old ABI")

    for kernel in (None, incompatible, lambda rows: []):
        monkeypatch.setattr(statewide, "_native", kernel)
        assert statewide._compute(weather, use_rust=True) == expected


@pytest.mark.skipif(statewide._native is None, reason="Requires the optional statewide extension")
def test_rayon_matches_reference_across_formula_boundaries():
    rows = list(
        product(
            [-20, 0, 10, 10.1, 26.69, 26.7, 28, 30.6, 42, 44.5, 50, 50.01],
            [0, 0.5, 4.99, 5, 9.99, 10, 12.99, 13, 50, 50.01, 85, 85.1, 100],
            [0, 4.799 / 3.6, 4.8 / 3.6, 4, 25],
        )
    )
    rows += [(float("nan"), 20, 1), (10, 120, 1), (1, 75, float("inf")), (4, 60, -1)]
    result = statewide._native(rows)
    assert len(result) == len(rows)
    for weather, scores in zip(rows, result):
        reference = statewide._reference(weather)
        if reference is None:
            assert scores is None
        else:
            assert scores == pytest.approx(reference, abs=1e-10, rel=1e-12)
            assert statewide._layers(scores) == statewide._layers(reference)


def test_only_geometry_is_reused_when_scrubbing_a_scenario():
    from src.climate.observatory import _snapshot_sites

    _snapshot_sites.cache_clear()
    first = simulated_snapshot(0.5, "baseline", 9, 42, 0)
    second = simulated_snapshot(0.5, "heat_dome", 9, 42, 0)
    later = simulated_snapshot(0.5, "baseline", 9, 42, 6)
    assert _snapshot_sites.cache_info().hits == 2
    assert first["timestamp"] != later["timestamp"]
    for a, b, c in zip(first["points"], second["points"], later["points"]):
        for field in ("lat", "lon", "elevation_m", "climate_zone"):
            assert a[field] == b[field] == c[field]
        assert b["temperature_c"] - a["temperature_c"] == pytest.approx(9.5, abs=0.01)
