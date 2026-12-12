"""Provider contract and outage regressions. No network, notifications or persistent DB."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import httpx
import pytest

from src.data_ingestion import live_feeds as feeds
from src.utils import address_monitor
from src.workers import data_worker

NOW = datetime(2026, 10, 31, 18, 25, tzinfo=timezone.utc)
MONITOR = {
    "id": 1, "label": "Test", "address": "Malibu", "latitude": 34.14, "longitude": -118.8,
    "wildfire_radius_miles": 25, "aqi_threshold": 100, "min_fire_risk": "very_high",
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    feeds._live_weather.cache_clear()
    monkeypatch.setattr(feeds, "_now", lambda: NOW)
    monkeypatch.setattr(httpx, "get", Mock(side_effect=httpx.ConnectError("no network")))
    notify = Mock(side_effect=AssertionError("unexpected notification"))
    monkeypatch.setattr(address_monitor, "dispatch_homelab_alert", notify)
    monkeypatch.setattr(data_worker, "dispatch_homelab_alert", notify)
    yield
    feeds._live_weather.cache_clear()


def respond(monkeypatch, data):
    response = httpx.Response(200, json=data, request=httpx.Request("GET", "https://example.org"))
    get = Mock(return_value=response)
    monkeypatch.setattr(httpx, "get", get)
    return get


def test_full_outage_cannot_clear_or_notify():
    report = address_monitor.evaluate_monitored_address(MONITOR, send_notifications=True)
    assert report["status"] == "unavailable" and not report["coverage_complete"]
    assert report["current_weather"] == {}
    assert report["air_quality"]["us_aqi"] is None
    assert report["triggered_alerts"] == []
    assert report["feeds"]["weather"]["status"] == "fallback"
    assert report["feeds"]["nws"]["status"] == "unavailable"
    assert feeds.fetch_calfire_active_incidents()["active_incidents"] is None


def test_offline_outlook_is_simulated_with_distinct_calendar_days():
    weather = feeds.fetch_open_meteo_point_weather(34.14, -118.8)
    assert weather["status"] == "fallback" and weather["observed_at"] is None
    assert weather["timeline"] == []
    assert [day["date"] for day in weather["outlook_7d"]] == [
        (NOW.date() + timedelta(days=n)).isoformat() for n in range(7)
    ]


def test_missing_stale_and_zero_aqi(monkeypatch):
    for stamp, aqi in ((NOW, None), (NOW - timedelta(days=1), 22)):
        respond(monkeypatch, {"current": {"time": stamp.isoformat(), "us_aqi": aqi}})
        result = feeds.fetch_open_meteo_air_quality(34, -118)
        assert result["status"] == "unavailable"
        assert result["us_aqi"] is None and result["category"] is None
    respond(monkeypatch, {"current": {"time": NOW.isoformat(), "us_aqi": 0, "pm2_5": 0}})
    result = feeds.fetch_open_meteo_air_quality(34, -118)
    assert result["status"] == "live" and result["us_aqi"] == result["pm2_5_ug_m3"] == 0
    assert result["pm10_ug_m3"] is None


def test_issued_warnings_require_matching_point_and_effective_time(monkeypatch):
    start, end = NOW - timedelta(hours=1), NOW + timedelta(hours=1)
    valid = {
        "event": "Red Flag Warning", "senderName": "NWS Los Angeles", "status": "Actual",
        "id": "example", "onset": start.isoformat(), "expires": end.isoformat(),
    }
    records = [valid, {**valid, "status": "Test"}, {**valid, "messageType": "Cancel"},
               {**valid, "onset": end.isoformat()}, {**valid, "ends": start.isoformat()},
               {**valid, "expires": start.isoformat()}]
    get = respond(monkeypatch, {"features": [{"properties": x} for x in records]})
    result = feeds.fetch_nws_california_alerts(latitude=34.14, longitude=-118.8)
    assert get.call_args.kwargs["params"] == {"point": "34.1400,-118.8000"}
    assert result["red_flag_warnings"] == result["total_alerts"] == 1
    assert result["alerts"][0]["issuer"] == valid["senderName"]
    assert result["alerts"][0]["expires"] == end.isoformat()
    assert result["alerts"][0]["url"].endswith("/example")
    monkeypatch.setattr(feeds, "fetch_nws_california_alerts", lambda **kwargs: result)
    monkeypatch.setattr(httpx, "get", Mock(side_effect=httpx.ConnectError("offline")))
    report = address_monitor.evaluate_monitored_address(MONITOR)
    assert report["status"] == "alert" and not report["coverage_complete"]
    assert [al["type"] for al in report["triggered_alerts"]] == ["red_flag_warning"]


def test_partial_coverage_and_choice_of_model_threshold(monkeypatch):
    weather = {"status": "live", "observed_at": NOW.isoformat(), "source": "Open-Meteo",
               "current": {"fwi": 22, "critical_fire_weather": False}}
    monkeypatch.setattr(feeds, "fetch_open_meteo_point_weather", lambda *_: weather)
    report = address_monitor.evaluate_monitored_address(MONITOR)
    assert report["status"] == "partial"
    report = address_monitor.evaluate_monitored_address({**MONITOR, "min_fire_risk": "high"})
    assert [al["type"] for al in report["triggered_alerts"]] == ["fire_danger"]
    weather["current"]["critical_fire_weather"] = True
    report = address_monitor.evaluate_monitored_address(MONITOR)
    assert [al["type"] for al in report["triggered_alerts"]] == ["fire_danger"]
    assert "warning" not in report["triggered_alerts"][0]["message"].lower()


def test_arcgis_errors_and_missing_acres(monkeypatch):
    respond(monkeypatch, {"error": {"message": "query failed"}})
    assert feeds.fetch_nifc_active_california_wildfires()["active_incidents"] is None
    get = respond(monkeypatch, {"features": [{"attributes": {"IncidentName": "Fire"},
                                               "geometry": {"x": -118.8, "y": 34.14}}]})
    result = feeds.fetch_nifc_active_california_wildfires()
    assert "IncidentSize" in get.call_args.kwargs["params"]["outFields"]
    assert result["incidents"][0]["acres"] is None


def test_noaa_worker_skips_missing_stations(monkeypatch):
    monkeypatch.setattr(data_worker, "init_db", Mock())
    monkeypatch.setattr(data_worker, "save_station_observation", Mock())
    monkeypatch.setattr(data_worker, "update_daily_fwi_state", Mock())
    monkeypatch.setattr(data_worker.WeatherSimulationEngine, "load_weather_stations",
                        lambda self: [{"station_id": "KLAX"}])
    report = data_worker.ingest_live_noaa_observations.run()
    assert report["status"] == "unavailable" and report["statewide_max_fwi"] is None
    data_worker.save_station_observation.assert_not_called()
    data_worker.update_daily_fwi_state.assert_not_called()


def test_hourly_forecast_spans_clock_change_and_carries_rain_forward(monkeypatch):
    start = NOW.replace(hour=0, minute=0) - timedelta(days=11)
    count = 19 * 24
    hourly = {
        "time": [(start + timedelta(hours=i)).isoformat() for i in range(count)],
        "temperature_2m": [32] * count, "relative_humidity_2m": [20] * count,
        "surface_pressure": [987] * count, "wind_speed_10m": [7.0] * count,
        "wind_direction_10m": [0.0] * count, "precipitation": [0] * count, "cloud_cover": [0] * count,
    }
    get = respond(monkeypatch, {"hourly": hourly})
    dry = feeds.fetch_open_meteo_point_weather(34.14, -118.8)
    assert dry["status"] == "live" and len(dry["timeline"]) == 25
    assert dry["timeline"][0]["fwi"] == dry["current"]["fwi"]
    assert dry["timeline"][0]["timestamp"].endswith("-07:00")
    assert dry["timeline"][-1]["timestamp"].endswith("-08:00")
    feeds.fetch_open_meteo_point_weather(34.14, -118.8)
    get.assert_called_once()

    # Rain later today affects tomorrow's moisture, never the current value.
    hourly["precipitation"][11 * 24 + 21] = 25.0
    respond(monkeypatch, {"hourly": hourly})
    feeds._live_weather.cache_clear()
    wet = feeds.fetch_open_meteo_point_weather(34.14, -118.8)
    assert wet["current"]["fwi"] == dry["current"]["fwi"]
    assert wet["timeline"][3]["rain_24h_mm"] == 25
    assert wet["outlook_7d"][1]["date"] == "2026-11-01"
    assert wet["outlook_7d"][1]["fwi"] < dry["outlook_7d"][1]["fwi"]

    hourly["temperature_2m"][11 * 24 + 18] = None
    respond(monkeypatch, {"hourly": hourly})
    feeds._live_weather.cache_clear()
    assert feeds.fetch_open_meteo_point_weather(34.14, -118.8)["status"] == "fallback"


def test_complete_coverage_can_return_clear(monkeypatch):
    monkeypatch.setattr(feeds, "fetch_open_meteo_point_weather",
                        lambda *_: {"status": "live", "observed_at": NOW.isoformat(), "current": {"fwi": 5}})
    monkeypatch.setattr(feeds, "fetch_open_meteo_air_quality",
                        lambda *_: {"status": "live", "us_aqi": 0})
    monkeypatch.setattr(feeds, "fetch_nws_california_alerts",
                        lambda **kwargs: {"status": "live", "alerts": []})
    for provider in ("fetch_calfire_active_incidents", "fetch_nifc_active_california_wildfires"):
        monkeypatch.setattr(feeds, provider, lambda: {"status": "live", "incidents": []})
    report = address_monitor.evaluate_monitored_address(MONITOR)
    assert report["status"] == "clear" and report["coverage_complete"]
    assert report["air_quality"]["us_aqi"] == 0


def test_missing_noaa_rain_is_partial_and_old_station_data_is_rejected(monkeypatch):
    props = {
        "timestamp": NOW.isoformat(), "temperature": {"value": 27}, "relativeHumidity": {"value": 20},
        "windSpeed": {"value": 36, "unitCode": "wmoUnit:km_h-1"}, "windDirection": {"value": 0},
        "barometricPressure": {"value": 99990},
    }
    respond(monkeypatch, {"properties": props})
    partial = feeds.fetch_nws_station_observation("KLAX")
    assert partial["status"] == "partial"
    assert partial["precipitation_mm_hr"] is None
    assert partial["conditions"].wind_speed == 10
    props["precipitationLastHour"] = {"value": 1.5, "unitCode": "wmoUnit:mm"}
    respond(monkeypatch, {"properties": props})
    obs = feeds.fetch_nws_station_observation("KLAX")
    assert obs["status"] == "live" and obs["precipitation_mm_hr"] == 1.5
    assert obs["observed_at"] == NOW.isoformat()
    props["timestamp"] = (NOW - timedelta(hours=12)).isoformat()
    respond(monkeypatch, {"properties": props})
    assert feeds.fetch_nws_station_observation("KLAX") is None


def test_alert_route_never_silently_uses_statewide_results_for_partial_point(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routes.live import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    get = respond(monkeypatch, {"features": []})
    assert client.get("/alerts?latitude=34.14").status_code == 422
    get.assert_not_called()
    assert client.get("/alerts?latitude=34.14&longitude=-118.8").json()["status"] == "live"
    assert get.call_args.kwargs["params"] == {"point": "34.1400,-118.8000"}
    assert client.get("/alerts").json()["total_alerts"] == 0
    assert get.call_args.kwargs["params"] == {"area": "CA"}
