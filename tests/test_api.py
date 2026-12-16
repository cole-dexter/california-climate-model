"""
Integration tests for the California Climate Model FastAPI application.
"""

from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_root_and_status_and_dashboard():
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["version"] == "4.0.0.dev0"

    r_status = client.get("/api/v1/status")
    assert r_status.status_code == 200
    assert r_status.json()["status"] == "operational"

    r_dash = client.get("/dashboard")
    assert r_dash.status_code == 200
    assert "California Climate" in r_dash.text


def test_health_and_prometheus_metrics():
    r = client.get("/health/")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"

    r_live = client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.json()["alive"] is True

    r_metrics = client.get("/metrics/")
    assert r_metrics.status_code == 200
    assert "climate_api_requests_total" in r_metrics.text


def test_climate_endpoints():
    # Current atmospheric diagnostics
    r = client.get("/api/v1/climate/current/37.7749/-122.4194?scenario=baseline")
    assert r.status_code == 200
    data = r.json()
    assert data["location"]["climate_zone"] == "bay_area_central_coast"
    assert "vpd_kpa" in data["thermodynamics"]
    assert "evapotranspiration_mm_hr" in data["radiation_and_energy"]

    # Hourly weather forecast
    r_fc = client.get("/api/v1/climate/forecast/34.0522/-118.2437?hours=12&scenario=santa_ana")
    assert r_fc.status_code == 200
    assert len(r_fc.json()["conditions"]) == 13

    # Climate zones, stations, scenarios, grid info, snapshot
    assert client.get("/api/v1/climate/climate-zones").json()["total_zones"] == 8
    assert client.get("/api/v1/climate/stations").json()["total_stations"] >= 10
    assert "santa_ana" in client.get("/api/v1/climate/scenarios").json()["scenarios"]
    assert client.get("/api/v1/climate/grid-info?resolution=0.5").json()["total_points"] > 50
    assert client.get("/api/v1/climate/statewide-snapshot?resolution=1.0").status_code == 200


def test_fire_risk_endpoints():
    # Quick assessment
    r = client.get("/api/v1/fire-risk/quick-assessment/34.14/-118.80?temperature=35&humidity=12&wind_speed=15")
    assert r.status_code == 200
    body = r.json()
    assert body["risk_level"] in ("very_high", "extreme")
    assert body["fire_indices"]["red_flag_warning"] is True

    # Scenario FWI endpoint
    r_fwi = client.get("/api/v1/fire-risk/fwi/39.8103/-121.4358?scenario=diablo_wind&month=10&days_since_rain=40")
    assert r_fwi.status_code == 200
    assert r_fwi.json()["fire_indices"]["fwi"] > 20.0

    # Immediate Rothermel elliptical spread
    r_spread = client.post(
        "/api/v1/fire-risk/spread-immediate",
        json={
            "ignition_latitude": 34.1408,
            "ignition_longitude": -118.8062,
            "temperature": 34.0,
            "humidity": 12.0,
            "wind_speed": 14.0,
            "wind_direction": 45.0,
            "vegetation_type": "chaparral",
            "time_hours": 6.0,
        },
    )
    assert r_spread.status_code == 200
    sp = r_spread.json()
    assert sp["fuel_model"] == "SH7"
    assert sp["spread_area_acres"] > 0
    assert sp["perimeter_geojson"]["geometry"]["type"] == "Polygon"

    # Vegetation types, history, model-info
    assert "chaparral" in client.get("/api/v1/fire-risk/vegetation-types").json()["vegetation_types"]
    assert len(client.get("/api/v1/fire-risk/history").json()["fire_incidents"]) >= 8
    assert client.get("/api/v1/fire-risk/model-info").json()["validation_metrics"]["r2"] >= 0.90
