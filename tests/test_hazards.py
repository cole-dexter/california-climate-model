"""Offline physical, source-integrity, date alignment and observed-event regressions."""

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.hazards import router
from src.climate.hazards import HazardRequest, outlook
from src.climate.replays import run_historical_replay
from src.data_ingestion import hazard_weather as feeds

app = FastAPI()
app.include_router(router, prefix="/api/v1")
client = TestClient(app)
START = datetime(2026, 9, 2, 5, tzinfo=timezone.utc)  # 22:00 Pacific on September 1
PATH = "/api/v1/hazards/outlook"


def series(count, start=START, **kwargs):
    return [{"timestamp": (start + timedelta(hours=i)).isoformat(), **kwargs} for i in range(count)]


def assess(timeline, **environment):
    return outlook(HazardRequest(timeline=timeline, environment=environment, latitude=37, longitude=-120))


def test_api_contract_missing_is_not_low():
    response = client.post(PATH, json={"timeline": series(1, fwi=40), "source": "Test"})
    assert response.status_code == 200
    result = response.json()
    assert result["source"] == "Test"
    assert set(result["summary"]) == {
        "flash_flood",
        "atmospheric_river",
        "debris_flow",
        "heat",
        "overnight_heat",
        "dry_lightning",
        "smoke",
        "compound",
    }
    for item in result["summary"].values():
        assert item["level"] == "unavailable" and item["value"] is None and item["available_hours"] == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"timeline": []},
        {"timeline": series(169)},
        {"timeline": series(3)[::2]},
        {"timeline": series(1) * 2},
        {"timeline": [{"timestamp": "2026-01-09T10:00:00"}]},
        {"timeline": series(1, humidity_pct=101)},
        {"timeline": series(1, precipitation_mm_hr=-1)},
        {"environment": {"lightning_probability_pct": -1}},
        {"environment": {"bankfull_cms": 0}},
        {"environment": {"wrong_units": 3}},
        {"longitude": -118.8},
    ],
)
def test_api_rejects_invalid_series(invalid):
    assert client.post(PATH, json={"timeline": series(1), **invalid}).status_code == 422


def test_flood_timing_saturation_and_bankfull():
    rows = series(6, precipitation_mm_hr=5)
    dry = assess(rows)
    wet = assess(rows, soil_saturation_pct=100)
    earlier = assess(rows, antecedent_rain_24h_mm=40)
    assert dry["hourly"][0]["hazards"]["flash_flood"]["metrics"]["runoff_1h_mm"] == 0
    assert earlier["hourly"][0]["hazards"]["flash_flood"]["metrics"]["runoff_1h_mm"] > 0
    assert wet["hourly"][0]["hazards"]["flash_flood"]["metrics"]["runoff_1h_mm"] == 5
    assert wet["hourly"][1]["hazards"]["flash_flood"]["metrics"]["liquid_3h_mm"] is None
    assert wet["hourly"][2]["hazards"]["flash_flood"]["metrics"]["liquid_3h_mm"] == 15
    assert wet["hourly"][5]["hazards"]["flash_flood"]["metrics"]["liquid_6h_mm"] == 30
    rows[1]["precipitation_mm_hr"] = None
    rows[3]["streamflow_cms"] = 26
    report = assess(rows, streamflow_cms=4, bankfull_cms=10)
    assert report["hourly"][1]["hazards"]["flash_flood"]["value"] is None
    assert report["hourly"][2]["hazards"]["flash_flood"]["metrics"]["liquid_3h_mm"] is None
    assert report["summary"]["flash_flood"]["value"] == 2.6
    assert report["summary"]["flash_flood"]["timestamp"] == rows[3]["timestamp"]


def test_snow_storage_and_melt_conserve_water():
    rows = series(5, precipitation_mm_hr=0, temperature_c=8)
    rows[0].update(temperature_c=-2, precipitation_mm_hr=2)
    result = assess(rows, snow_water_equivalent_mm=1)
    stats = [r["hazards"]["flash_flood"]["metrics"] for r in result["hourly"]]
    assert [v["snow_water_equivalent_mm"] for v in stats] == [3, 2, 1, 0, 0]
    assert [v["liquid_1h_mm"] for v in stats] == [0, 1, 1, 1, 0]


def test_debris_requires_scar_and_distinguishes_bursts():
    rows = series(1, precipitation_mm_hr=13)
    site = dict(burn_age_months=4, burn_severity_pct=55, slope_deg=31)
    assert assess(rows)["summary"]["debris_flow"]["value"] is None
    first = assess(rows, **site)["summary"]["debris_flow"]
    assert "Uniform" in first["detail"] and first["level"] == "elevated"
    rows[0]["rain_15min_mm"] = 13
    burst = assess(rows, **site)["summary"]["debris_flow"]
    assert burst["level"] == "extreme"
    assert burst["value"] == pytest.approx(first["metrics"]["screen_if_concentrated"], abs=0.001)
    assert assess(rows, **{**site, "burn_severity_pct": 0})["summary"]["debris_flow"]["value"] == 0


def test_ivt_requires_column_and_duration_resets_on_gap():
    rows = series(5, precipitation_mm_hr=30, ivt_kg_m_s=500)
    rows[2]["ivt_kg_m_s"] = None
    result = assess(rows)
    durations = [r["hazards"]["atmospheric_river"]["metrics"]["hours_at_or_above_250"] for r in result["hourly"]]
    assert durations == [1, 2, None, 1, 2]
    assert result["summary"]["atmospheric_river"]["available_hours"] == 4


@pytest.mark.parametrize(
    "start,n",
    [
        (START, 9),
        (datetime(2026, 3, 8, 6, tzinfo=timezone.utc), 8),
        (datetime(2026, 11, 1, 5, tzinfo=timezone.utc), 10),
    ],
)
def test_night_uses_elapsed_hours_including_clock_changes(start, n):
    rows = series(n, start, temperature_c=29, humidity_pct=50)
    rows[3]["temperature_c"] = 24
    assert assess(rows)["summary"]["overnight_heat"]["value"] == 24
    assert assess(rows[:-1])["summary"]["overnight_heat"]["value"] is None
    rows[3]["temperature_c"] = None
    assert assess(rows)["summary"]["overnight_heat"]["value"] is None


def test_heat_and_drought_combination():
    rows = series(1, temperature_c=35, humidity_pct=60, wind_speed_ms=9, days_since_rain=2)
    result = assess(rows, drought_category=2)["summary"]
    assert result["heat"]["value"] == pytest.approx(45.05, abs=0.1)
    assert result["compound"]["level"] == "extreme"
    assert assess(rows)["summary"]["compound"]["value"] == 2
    assert assess(rows, soil_saturation_pct=12)["summary"]["compound"]["value"] == 3


def test_dry_lightning_is_conditional_and_uses_no_independence_assumption():
    rows = series(2, precipitation_mm_hr=0, precipitation_probability_pct=30)
    rows[1]["precipitation_mm_hr"] = 3
    assert assess(rows)["summary"]["dry_lightning"]["value"] is None
    result = assess(rows, lightning_probability_pct=60)
    first = result["hourly"][0]["hazards"]["dry_lightning"]
    assert first["value"] == 60
    assert first["metrics"]["lightning_without_measurable_rain_min_pct"] == 30
    assert first["metrics"]["lightning_without_measurable_rain_max_pct"] == 60
    assert result["hourly"][1]["hazards"]["dry_lightning"]["value"] == 0


def test_pm_mass_balance_transport_ambient_override_and_calm_guard():
    rows = series(3, wind_speed_ms=5, wind_direction_deg=270)
    rows[1]["pm25_ug_m3"] = 40
    rows[2]["wind_speed_ms"] = 0.5
    result = assess(rows, smoke_emission_g_s=10, mixing_height_m=100, plume_width_m=1000, background_pm25_ug_m3=7)
    first, second, calm = [h["hazards"]["smoke"] for h in result["hourly"]]
    assert first["metrics"]["increment_ug_m3"] == 20 and first["value"] == 27
    assert first["metrics"]["transport_bearing_deg"] == 90 and first["metrics"]["travel_km"] == 18
    assert second["metrics"]["plume_longitude"] > first["metrics"]["plume_longitude"] > -120
    assert second["value"] == 40
    assert calm["value"] is None and "wind of at least 1 m/s" in calm["missing"]


def test_observation_regressions():
    """Archived IEM observations are inputs here, not calibration targets. See docs/hazards.md."""
    with (Path(__file__).parents[1] / "data/hazards/station_checks.csv").open() as f:
        archive = [{k: v for k, v in row.items() if v} for row in csv.DictReader(f)]
    heat = [assess([row])["summary"]["heat"] for row in archive if row["station"] != "BLU"]
    assert len(heat) == 135
    assert max(x["value"] for x in heat) == 46.111
    assert sum(x["level"] == "extreme" for x in heat) == 5
    storm = assess([row for row in archive if row["station"] == "BLU"])
    assert storm["hourly"][-1]["hazards"]["flash_flood"]["metrics"]["liquid_6h_mm"] == 34.544
    assert storm["summary"]["atmospheric_river"]["value"] is None
    replay = run_historical_replay("atmospheric_river_2023")
    simulated = assess(replay["timeline"])
    assert simulated["summary"]["flash_flood"]["value"] > storm["summary"]["flash_flood"]["value"]


def _profile(n=1):
    """A fixed vapor pressure column with 10 m/s winds from the west."""
    import math

    units = {"surface_pressure": "hPa", "boundary_layer_height": "m", "precipitation_probability": "%"}
    samples = {"surface_pressure": [850] * n, "boundary_layer_height": [200] * n, "precipitation_probability": [0] * n}
    for level in [None, *feeds.LEVELS]:
        # Invert the humidity conversion to set specific humidity to 0.005 everywhere.
        vapor = 0.005 * (level or 850) / (0.622 + 0.378 * 0.005)
        rh = 100 * vapor / (6.112 * math.exp(17.67 * 15 / (15 + 243.5)))
        for k, unit, value in [
            ("temperature", "°C", 15),
            ("relative_humidity", "%", rh),
            ("wind_speed", "m/s", 10),
            ("wind_direction", "°", 270),
        ]:
            suffix = f"{level}hPa" if level else ("10m" if k.startswith("wind") else "2m")
            name = k + "_" + suffix
            units[name] = unit
            samples[name] = [value] * n
    return samples, units


def test_ivt_dimension_below_ground_exclusion_vector_cancellation_and_gaps():
    samples, units = _profile()
    samples["temperature_925hPa"] = [None]  # Below this site's ground
    assert feeds._ivt(samples, units, 0) == pytest.approx(0.005 * 10 * 55000 / 9.80665, abs=0.01)
    for level in feeds.LEVELS:
        if level <= 550:
            samples[f"wind_direction_{level}hPa"] = [90]
    assert feeds._ivt(samples, units, 0) == 0
    samples["temperature_700hPa"] = [None]
    assert feeds._ivt(samples, units, 0) is None


def test_optional_weather_valid_time_alignment_and_partial_outages(monkeypatch):
    now = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)
    times = [(now + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(25)]
    samples, units = _profile(25)
    samples["time"] = times
    pm = {"time": times[::-1], "pm2_5": list(reversed(range(25)))}

    def serve(url, **kwargs):
        if url == feeds.OPEN_METEO_AIR_QUALITY_URL:
            data = {"hourly": pm, "hourly_units": {"pm2_5": "μg/m³"}}
        else:
            data = {"hourly": samples, "hourly_units": units}
        return httpx.Response(200, json={"utc_offset_seconds": 0, **data}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", serve)
    feeds._fetch.cache_clear()
    live = feeds.hazard_weather(37, -120, now)
    assert live["status"] == "live" and len(live["timeline"]) == 25
    a, b = live["timeline"][:2]
    assert a["timestamp"].endswith("01:00:00-07:00") and b["timestamp"].endswith("01:00:00-08:00")
    assert a["pm25_ug_m3"] == 0 and b["pm25_ug_m3"] == 1
    assert a["mixing_height_m"] == 200 and a["precipitation_probability_pct"] == 0
    assert a["ivt_kg_m_s"] == pytest.approx(280.42, abs=0.02)
    pm["time"] = times[1:]  # air-quality forecast has no current timestamp
    units["wind_speed_500hPa"] = "km/h"  # bad units should block only IVT
    partial = feeds.hazard_weather(37, -120, now + timedelta(minutes=5))
    assert partial["status"] == "partial"
    assert "pm25_ug_m3" not in partial["timeline"][0]
    assert "ivt_kg_m_s" not in partial["timeline"][0]
    assert partial["timeline"][0]["mixing_height_m"] == 200

    def fail(*a, **kw):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(httpx, "get", fail)
    assert client.get("/api/v1/hazards/weather?latitude=120&longitude=-118").status_code == 422
    response = client.get("/api/v1/hazards/weather?latitude=34&longitude=-118")
    assert response.status_code == 200 and response.json()["timeline"] == []
    offline = feeds.hazard_weather(37, -120, now + timedelta(minutes=10))
    assert offline["status"] == "unavailable" and offline["timeline"] == []
    feeds._fetch.cache_clear()
