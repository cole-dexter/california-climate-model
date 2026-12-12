"""End-to-end weather inputs for immediate and queued Rothermel ellipses."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.api.routes import fire_risk
from src.climate.geography import CaliforniaGeography
from src.data_ingestion import live_feeds
from src.fire_risk.fire_indices import calculate_erc_proxy, calculate_fuel_moisture_suite
from src.workers import fire_risk_worker

client = TestClient(app)
BASE = "/api/v1/fire-risk"
WEATHER = {
    "ignition_latitude": 34.1408, "ignition_longitude": -118.8062, "vegetation_type": "chaparral",
    "temperature": 30, "humidity": 20, "wind_speed": 8, "wind_direction": 30,
}


@pytest.mark.parametrize(("days", "month"), [(0, 4), (7, 9), (96, 10)])
def test_ellipse_uses_selected_dry_spell_and_local_month(monkeypatch, days, month):
    request = {**WEATHER, "days_since_rain": days, "month": month}
    response = client.post(f"{BASE}/spread-immediate", json=request)
    assert response.status_code == 200
    immediate = response.json()
    fuel = calculate_fuel_moisture_suite(30, 20, days, month)
    assert immediate["live_fuel_moisture_pct"] == fuel["fm_live_woody_pct"]
    assert immediate["erc_index"] == calculate_erc_proxy(
        immediate["fuel_moisture_pct"], fuel["fm_100hr_pct"], fuel["fm_live_woody_pct"], days,
    )
    elevation = CaliforniaGeography.estimate_elevation(34.1408, -118.8062)
    assert immediate["ignition_point"]["elevation_m"] == round(elevation, 1)

    # Exercise the API-to-worker boundary without contacting a broker or backend.
    queued = {}
    task = fire_risk_worker.predict_fire_spread
    monkeypatch.setattr(fire_risk_worker, "FireRiskEngine", lambda: fire_risk._fire_engine)
    monkeypatch.setattr(task, "update_state", lambda **kwargs: None)

    def dispatch(*args, **kwargs):
        queued.update(task.run(*args, **kwargs))
        return SimpleNamespace(id="test")

    monkeypatch.setattr(task, "delay", dispatch)
    assert client.post(f"{BASE}/predict-spread", json=request).status_code == 200
    for key in ("live_fuel_moisture_pct", "fuel_moisture_pct", "erc_index", "spread_area_acres"):
        assert queued[key] == immediate[key]
    assert queued["ignition_point"]["elevation"] == elevation


def test_live_ellipse_can_use_nighttime_uv_and_precipitation(monkeypatch):
    stamp = datetime(2026, 1, 1, 6, tzinfo=timezone.utc)  # 22:00 Pacific on December 31
    start = stamp.replace(hour=0) - timedelta(days=11)
    count = 19 * 24
    hourly = {
        "time": [(start + timedelta(hours=i)).isoformat() for i in range(count)],
        "temperature_2m": [15] * count, "relative_humidity_2m": [46] * count,
        "surface_pressure": [995] * count, "wind_speed_10m": [8] * count,
        "wind_direction_10m": [30] * count, "precipitation": [0] * count,
        "cloud_cover": [40] * count, "uv_index": [0] * count,
    }
    hourly["precipitation"][11 * 24 + 6] = 1.2
    hourly["uv_index"][11 * 24 + 7] = None
    payload = {"elevation": 325, "hourly": hourly}
    response = httpx.Response(200, json=payload, request=httpx.Request("GET", live_feeds.OPEN_METEO_FORECAST_URL))
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: response)
    monkeypatch.setattr(live_feeds, "_now", lambda: stamp)
    weather = live_feeds.fetch_open_meteo_point_weather(34.1408, -118.8062)
    assert weather["status"] == "live"
    current = weather["timeline"][0]
    month = datetime.fromisoformat(current["timestamp"]).month
    assert current["days_since_rain"] == current["uv_index"] == 0
    assert month == 12 and weather["timeline"][1]["uv_index"] is None
    request = {
        **WEATHER, "ignition_elevation": weather["location"]["elevation_m"], "month": month,
        "days_since_rain": current["days_since_rain"], "uv_index": current["uv_index"],
        "temperature": current["temperature_c"], "humidity": current["humidity_pct"],
        "precipitation": current["precipitation_mm_hr"],
    }
    ellipse = client.post(f"{BASE}/spread-immediate", json=request).json()
    assert ellipse["ignition_point"]["elevation_m"] == 325
    assert ellipse["live_fuel_moisture_pct"] == calculate_fuel_moisture_suite(15, 46, 0, 12)["fm_live_woody_pct"]
    sunny = client.post(f"{BASE}/spread-immediate", json={**request, "uv_index": 8}).json()
    assert ellipse["fuel_moisture_pct"] > sunny["fuel_moisture_pct"]
