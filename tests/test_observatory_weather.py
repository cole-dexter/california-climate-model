"""Regression checks for the observatory's source, clock and spatial alignment."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.climate import observatory
from src.climate.models import GeographicPoint
from src.climate.observatory import scenario_steps
from src.climate.weather_engine import WeatherSimulationEngine
from src.data_ingestion import forecast_grid as grid, live_feeds
from src.fire_risk.fire_indices import evaluate_fire_weather_indices

client = TestClient(app)
BASE = "/api/v1/climate"


def test_shared_scenario_clock_across_all_panels():
    args = {"month": 1, "seed": 117, "scenario": "santa_ana"}
    frame_args = {**args, "hour": 14}
    grid_frame = client.get(f"{BASE}/statewide-snapshot", params={**frame_args, "resolution": 1}).json()
    point = grid_frame["points"][0]
    assert len({p["wind_direction_deg"] for p in grid_frame["points"]}) > 3
    assert point["snow_depth_m"] is None and point["soil_moisture_m3_m3"] is None
    site = f'{point["lat"]}/{point["lon"]}'
    timeline = client.get(f"{BASE}/timeline/{site}", params={**args, "days_since_rain": 60}).json()
    assert len(timeline["timeline"]) == 25
    frame = timeline["timeline"][14]
    assert frame["timestamp"] == "2025-01-16T05:00:00-08:00"
    assert frame["timestamp"] == grid_frame["timestamp"]
    for name in ("temperature_c", "humidity_pct", "wind_speed_ms", "wind_direction_deg", "vpd_kpa"):
        assert frame[name] == point[name]
    forecast = client.get(f"{BASE}/forecast/{site}", params=args).json()["conditions"][14]
    assert forecast["wind_direction"] == frame["wind_direction_deg"]
    assert forecast["temperature"] == frame["temperature_c"]
    diagnostics = client.get(f"{BASE}/current/{site}", params=frame_args).json()
    assert diagnostics["timestamp"] == frame["timestamp"]
    assert diagnostics["conditions"]["wind_direction_deg"] == frame["wind_direction_deg"]
    assert diagnostics["conditions"]["temperature_c"] == frame["temperature_c"]
    params = {"month": 1, "seed": 117, "hour": 14, "days_since_rain": 60}
    comparisons = client.get(
        f"{BASE}/compare-scenarios/{site}", params={**params, "all_scenarios": True}
    ).json()["comparisons"]
    assert len(comparisons) == 9
    row = next(x for x in comparisons if x["scenario"] == args["scenario"])
    assert row["fwi"] == frame["fwi"]
    assert row["temperature_c"] == frame["temperature_c"]
    assert row["timestamp"] == frame["timestamp"]
    fwi = client.get(f"/api/v1/fire-risk/fwi/{site}", params={**params, "scenario": args["scenario"]}).json()
    assert fwi["fire_indices"]["fwi"] == frame["fwi"]
    assert fwi["risk_score"] == frame["risk_score"]
    assert fwi["critical_fire_weather"] == frame["critical_fire_weather"]


def test_matching_seed_pairs_the_weather_forcing():
    model = WeatherSimulationEngine()
    point = GeographicPoint(39.0, -122.0, 400.0)
    start = datetime(2025, 7, 15, 15)
    ref = model.generate_weather_forecast(point, start, seed=123)
    again = model.generate_weather_forecast(point, start, seed=123)
    warmed = model.generate_weather_forecast(point, start, scenario="ssp5_85_2100", seed=123)
    other = model.generate_weather_forecast(point, start, seed=124)
    assert ref.conditions == again.conditions
    assert ref.conditions != other.conditions
    for a, b in zip(ref.conditions, warmed.conditions):
        assert b.temperature - a.temperature == pytest.approx(4.8, abs=0.01)
        assert a.wind_direction == b.wind_direction


def test_rain_accumulates_and_moisture_carries_forward_once_per_day():
    pt = GeographicPoint(39.2774, -120.7099, 1609)
    frames = list(scenario_steps(pt, "atmospheric_river", month=1, seed=42, days_since_rain=35))
    rain = sum(frame.conditions.precipitation for frame in frames[1:])
    assert rain > 1
    last = frames[-1]
    assert last.dry_days == 0
    assert last.as_dict()["rain_24h_mm"] == round(rain, 2)
    expected = evaluate_fire_weather_indices(
        last.conditions, month=1, days_since_rain=0, rain_24h_mm=rain, previous=frames[0].indices,
    )
    assert last.indices == expected


def test_first_shower_resets_clock_but_preserves_antecedent_drought():
    pt = GeographicPoint(39.2774, -120.7099, 1609)
    drought_codes = []
    for days in [0, 35]:
        frames = scenario_steps(pt, "atmospheric_river", month=1, seed=42, days_since_rain=days)
        first_wet = next(f for f in frames if f.conditions.precipitation >= 0.2)
        assert first_wet.dry_days == 0
        drought_codes.append(first_wet.indices.dc)
    assert drought_codes[1] > drought_codes[0]


@pytest.mark.parametrize(("start", "clock"), [
    (datetime(2025, 3, 9, 1, tzinfo=observatory.PACIFIC), "2025-03-09T03:00:00-07:00"),
    (datetime(2025, 11, 2, 1, tzinfo=observatory.PACIFIC), "2025-11-02T01:00:00-08:00"),
])
def test_scenario_and_offline_hours_follow_elapsed_time(start, clock, monkeypatch):
    monkeypatch.setattr(observatory, "scenario_start", lambda month: start)
    snapshot = observatory.simulated_snapshot(1, "baseline", None, 42, 1)
    sample = snapshot["points"][0]
    pt = GeographicPoint(sample["lat"], sample["lon"])
    frames = list(scenario_steps(pt, "baseline", None, 42, 35))
    assert frames[1].time.isoformat() == snapshot["timestamp"] == clock
    assert frames[1].conditions.temperature == sample["temperature_c"]
    assert frames[-1].time.timestamp() - start.timestamp() == 24 * 3600

    monkeypatch.setattr(live_feeds, "_now", lambda: datetime.fromisoformat(clock).astimezone(timezone.utc))

    def offline(*args):
        raise httpx.ConnectTimeout("offline")

    monkeypatch.setattr(live_feeds, "_live_weather", offline)
    fallback = live_feeds.fetch_open_meteo_point_weather(pt.latitude, pt.longitude)
    assert fallback["current"]["timestamp"] == clock
    assert len(fallback["outlook_7d"]) == 7


def test_replay_uses_local_event_clock():
    event = client.get(f"{BASE}/replays/camp_fire_2018").json()
    frame = event["timeline"][4]
    assert frame["timestamp"] == "2018-11-08T10:00:00-08:00"
    assert frame["temperature_c"] == 17.8
    assert frame["critical_fire_weather"] is True
    assert event["location"]["elevation_m"] == 670
    assert event["status"] == "historical"


@pytest.fixture
def sample_grid(monkeypatch):
    grid._load.cache_clear()
    grid._fetch_hour.cache_clear()
    sites = [GeographicPoint(35, -119), GeographicPoint(37, -120)]
    monkeypatch.setattr(grid, "_grid", lambda: sites)
    yield datetime(2025, 11, 2, 8, tzinfo=timezone.utc)
    grid._load.cache_clear()
    grid._fetch_hour.cache_clear()


def _response(data):
    return httpx.Response(200, json=data, request=httpx.Request("GET", grid.OPEN_METEO_FORECAST_URL))


def test_live_grid_matches_utc_hours_and_keeps_missing_readings_null(sample_grid, monkeypatch):
    start = sample_grid
    rows = [{
        "elevation": 200.0, "hourly": {
            "time": [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(2)],
            "temperature_2m": [14, 15], "relative_humidity_2m": [42, 40],
            "surface_pressure": [1000, 1000], "cloud_cover": [10, 0],
            "wind_speed_10m": [1.2, 2.2], "wind_direction_10m": [0, 180],
            "precipitation": [0, 0], "snow_depth": [0, None], "soil_moisture_0_to_1cm": [0.2, None],
        },
    } for _ in range(2)]
    rows[1]["hourly"]["temperature_2m"][1] = None
    calls = []

    def fetch(url, *, params, timeout):
        calls.append(params)
        return _response(rows)

    monkeypatch.setattr(httpx, "get", fetch)
    first, second = (grid.live_snapshot(i, start) for i in [0, 1])
    assert len(calls) == 1 and calls[0]["wind_speed_unit"] == "ms"
    assert first["timestamp"] == "2025-11-02T01:00:00-07:00"
    assert second["timestamp"] == "2025-11-02T01:00:00-08:00"
    assert first["status"] == "live" and first["total_points"] == 2
    assert second["status"] == "partial" and second["total_points"] == 1
    assert first["points"][0]["snow_depth_m"] == 0
    assert first["points"][0]["soil_moisture_m3_m3"] == 0.2
    assert second["points"][0]["snow_depth_m"] is None
    assert second["points"][0]["soil_moisture_m3_m3"] is None
    assert second["points"][0]["temperature_c"] == 15


def test_stale_provider_cycle_does_not_fill_future_grid_hours(sample_grid, monkeypatch):
    future = (sample_grid + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    rows = [{"hourly": {"time": [future]}} for _ in range(2)]
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: _response(rows))
    frame = grid.live_snapshot(1, sample_grid)
    assert frame["status"] == "unavailable"
    assert frame["fetched_at"] is None


def test_unavailable_weather_never_uses_simulation_on_live_map(sample_grid, monkeypatch):
    calls = []

    def offline(*args, **kwargs):
        calls.append(args)
        raise httpx.ConnectTimeout("offline")

    monkeypatch.setattr(httpx, "get", offline)
    for i in [0, 1, 2]:
        frame = grid.live_snapshot(i, sample_grid)
        assert frame["status"] == "unavailable" and frame["points"] == []
    assert len(calls) == 1
    grid.live_snapshot(0, sample_grid + timedelta(minutes=1))
    assert len(calls) == 2
    monkeypatch.setattr(live_feeds, "_live_weather", offline)
    report = client.get(f"{BASE}/timeline/34/-118?live=true").json()
    assert report["status"] == "unavailable" and report["timeline"] == []


def test_invalid_inputs_are_not_silently_interpreted_as_baseline():
    for suffix in ["hour=25", "scenario=invalid", "seed=-1"]:
        assert client.get(f"{BASE}/statewide-snapshot?{suffix}").status_code == 422
