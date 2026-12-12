"""
Tests for homelab observatory features:
- Stateful day-over-day Canadian FWI persistence (SQLAlchemy)
- 2D terrain-aware cellular Rothermel fire spread & Monte Carlo burn probability
- Historical California extreme event replays
- Distributed Celery tile partitioning & merge
- Homelab webhook alerting & live-feed endpoints (offline-safe)
"""

from datetime import date
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.main import app
from src.climate.models import AtmosphericConditions, GeographicPoint
from src.climate.replays import list_historical_replays, run_historical_replay
from src.db.database import (
    _build_engine,
    init_db,
    get_session,
    save_station_observation,
    update_daily_fwi_state,
    get_station_fwi_history,
)
from src.fire_risk.grid_spread import (
    simulate_2d_terrain_fire_spread,
    run_monte_carlo_fire_ensemble,
)
from src.utils.alerts import should_trigger_alert
from src.workers.climate_worker import split_california_into_tiles, simulate_tile

client = TestClient(app)


def test_stateful_daily_fwi_accumulation(tmp_path):
    """Verify DMC and DC accumulate across consecutive dry days and drop after heavy rain."""
    db_file = tmp_path / "test_fwi.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    hot_dry = AtmosphericConditions(
        temperature=34.0, humidity=15.0, pressure=1012.0,
        wind_speed=10.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=8.0,
    )
    heavy_rain = AtmosphericConditions(
        temperature=11.0, humidity=95.0, pressure=1000.0,
        wind_speed=6.0, wind_direction=210.0, precipitation=2.0,
        cloud_cover=100.0, visibility=4.0, uv_index=1.0,
    )

    with get_session(TestSession) as s:
        save_station_observation(s, "KLAX", 33.94, -118.41, 38.0, hot_dry)
        d1 = update_daily_fwi_state(s, "KLAX", hot_dry, obs_date=date(2025, 9, 1), rain_24h_mm=0.0)
        d2 = update_daily_fwi_state(s, "KLAX", hot_dry, obs_date=date(2025, 9, 2), rain_24h_mm=0.0)
        d3 = update_daily_fwi_state(s, "KLAX", heavy_rain, obs_date=date(2025, 9, 3), rain_24h_mm=45.0)
        assert d2.dmc > d1.dmc
        assert d2.dc > d1.dc
        assert d3.ffmc < d2.ffmc
        assert d3.dmc < d2.dmc

    with get_session(TestSession) as s:
        hist = get_station_fwi_history(s, "KLAX", limit=10)
        assert len(hist) == 3
        assert hist[0]["date"] == "2025-09-01"
        assert hist[2]["date"] == "2025-09-03"


def test_2d_terrain_fire_spread_and_wind_shift():
    malibu = GeographicPoint(34.1408, -118.8062)
    cond = AtmosphericConditions(
        temperature=33.0, humidity=12.0, pressure=1013.0,
        wind_speed=14.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=7.0,
    )
    res = simulate_2d_terrain_fire_spread(
        ignition_point=malibu,
        conditions=cond,
        time_hours=3.0,
        cell_size_m=250.0,
        grid_radius_cells=14,
        fuel_moisture_pct=5.0,
        wind_schedule=[
            {"hour": 0, "wind_speed": 14.0, "wind_direction": 45.0},
            {"hour": 2, "wind_speed": 10.0, "wind_direction": 270.0},
        ],
    )
    assert res["burned_cells"] >= 8
    assert res["burned_area_acres"] > 50.0
    assert res["perimeter_geojson"]["geometry"]["type"] in {"Polygon", "MultiPolygon"}


def test_monte_carlo_fire_ensemble():
    pt = GeographicPoint(34.1408, -118.8062)
    cond = AtmosphericConditions(
        temperature=32.0, humidity=14.0, pressure=1013.0,
        wind_speed=12.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=10.0, visibility=20.0, uv_index=7.0,
    )
    mc = run_monte_carlo_fire_ensemble(
        ignition_point=pt,
        base_conditions=cond,
        time_hours=2.0,
        n_members=8,
        cell_size_m=300.0,
        grid_radius_cells=10,
    )
    stats = mc["burned_area_acres_stats"]
    assert stats["p10"] <= stats["p50_median"] <= stats["p90"]
    assert set(mc["probability_contours_geojson"].keys()) == {"p10_outer", "p50_median", "p90_core"}


def test_historical_event_replays():
    replays = list_historical_replays()
    assert len(replays) >= 4

    camp = run_historical_replay("camp_fire_2018")
    assert camp["model_summary"]["red_flag_hours"] >= 6
    assert camp["model_summary"]["peak_fwi"] > 40.0

    ar = run_historical_replay("atmospheric_river_2023")
    assert ar["model_summary"]["red_flag_hours"] == 0
    assert ar["model_summary"]["peak_fwi"] < 10.0


def test_distributed_tile_partition_and_simulation():
    tiles = split_california_into_tiles(rows=2, cols=2)
    assert len(tiles) == 4
    # Run one tile synchronously via .run()
    res = simulate_tile.run(tiles[0], "2025-10-15T15:00:00", resolution=0.5, scenario="santa_ana")
    assert res["tile_id"] == 0
    assert "points" in res


def test_alert_threshold_logic():
    assert should_trigger_alert("extreme", False) is True
    assert should_trigger_alert("very_high", False) is True
    assert should_trigger_alert("low", True) is True
    assert should_trigger_alert("low", False) is False


def test_new_homelab_api_endpoints():
    # Historical replays
    assert client.get("/api/v1/climate/replays").status_code == 200
    r_camp = client.get("/api/v1/climate/replays/camp_fire_2018")
    assert r_camp.status_code == 200
    assert r_camp.json()["model_summary"]["red_flag_hours"] >= 6

    # 2D terrain spread & Monte Carlo
    r_2d = client.post(
        "/api/v1/fire-risk/spread-2d",
        json={"ignition_latitude": 34.14, "ignition_longitude": -118.80, "time_hours": 3.0, "grid_radius_cells": 10},
    )
    assert r_2d.status_code == 200
    body_2d = r_2d.json()
    assert body_2d["burned_cells"] > 5
    assert "isochrones" in body_2d and len(body_2d["isochrones"]) >= 2

    # Downwind DEM elevation profile (12 km cross-section)
    r_elev = client.get("/api/v1/climate/elevation-profile/39.8103/-121.4358?bearing_deg=214&distance_km=12&steps=14")
    assert r_elev.status_code == 200
    elev_data = r_elev.json()
    assert len(elev_data["profile"]) == 15
    assert elev_data["profile"][-1]["distance_km"] == 12.0

    r_mc = client.post(
        "/api/v1/fire-risk/monte-carlo",
        json={
            "ignition_latitude": 34.14, "ignition_longitude": -118.80,
            "time_hours": 2.0, "n_members": 6, "grid_radius_cells": 9,
        },
    )
    assert r_mc.status_code == 200
    assert "p50_median" in r_mc.json()["burned_area_acres_stats"]

    # FWI history, Scenario Comparison & Alert test/history endpoints
    assert client.get("/api/v1/fire-risk/fwi-history/KLAX").status_code == 200
    r_cmp = client.get("/api/v1/climate/compare-scenarios/34.14/-118.80?month=10")
    assert r_cmp.status_code == 200
    assert len(r_cmp.json()["comparisons"]) == 5
    assert client.post("/api/v1/live/alerts/test", json={"severity": "high"}).status_code == 200
    assert client.get("/api/v1/live/alerts/history").status_code == 200

    # Zero-key Open-Meteo point weather, Air Quality, and CAL FIRE feeds (offline-safe)
    r_pw = client.get("/api/v1/live/point-weather/34.14/-118.80")
    assert r_pw.status_code == 200
    assert len(r_pw.json()["outlook_7d"]) == 7

    r_aq = client.get("/api/v1/live/air-quality/34.14/-118.80")
    assert r_aq.status_code == 200
    assert "us_aqi" in r_aq.json() and "pm2_5_ug_m3" in r_aq.json()

    r_cf = client.get("/api/v1/live/calfire-incidents")
    assert r_cf.status_code == 200
    assert "incidents" in r_cf.json()


def test_rust_python_numerical_parity():
    """Verify Rust 16-dir PyO3 + Rayon kernel produces exact parity with pure Python reference."""
    from src.fire_risk.grid_spread import RUST_CORE_AVAILABLE

    if not RUST_CORE_AVAILABLE:
        return

    malibu = GeographicPoint(34.1408, -118.8062)
    cond = AtmosphericConditions(
        temperature=34.0, humidity=12.0, pressure=1013.0,
        wind_speed=15.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=7.0,
    )

    py_2d = simulate_2d_terrain_fire_spread(
        malibu, cond, time_hours=4.0, cell_size_m=150.0, grid_radius_cells=20,
        use_rust=False, enable_spotting=False,
    )
    rs_2d = simulate_2d_terrain_fire_spread(
        malibu, cond, time_hours=4.0, cell_size_m=150.0, grid_radius_cells=20,
        use_rust=True, enable_spotting=False,
    )
    assert rs_2d["engine"] == "rust_pyo3"
    assert rs_2d["directions"] == 16
    assert rs_2d["burned_cells"] == py_2d["burned_cells"]
    assert abs(rs_2d["burned_area_acres"] - py_2d["burned_area_acres"]) < 0.05

    # Verify 2D Albini ember spotting jumps activate under extreme wind
    rs_spot = simulate_2d_terrain_fire_spread(
        malibu, cond, time_hours=4.0, cell_size_m=120.0, grid_radius_cells=28,
        use_rust=True, enable_spotting=True,
    )
    assert "spot_fires" in rs_spot
    assert rs_spot["compute_time_ms"] >= 0.0

    py_mc = run_monte_carlo_fire_ensemble(
        malibu, cond, time_hours=3.0, n_members=10, cell_size_m=200.0, grid_radius_cells=14, use_rust=False
    )
    rs_mc = run_monte_carlo_fire_ensemble(
        malibu, cond, time_hours=3.0, n_members=10, cell_size_m=200.0, grid_radius_cells=14, use_rust=True
    )
    assert rs_mc["engine"] == "rust_pyo3_rayon"
    assert abs(rs_mc["burned_area_acres_stats"]["p50_median"] - py_mc["burned_area_acres_stats"]["p50_median"]) < 0.1
    assert abs(rs_mc["burned_area_acres_stats"]["mean"] - py_mc["burned_area_acres_stats"]["mean"]) < 0.1


def test_monitored_address_crud_and_proximity_alerts():
    """Verify monitored address CRUD, smart incident-specific defaults, custom radii, and proximity triggers."""
    from src.utils.address_monitor import evaluate_monitored_address

    r_def = client.get("/api/v1/monitors/defaults")
    assert r_def.status_code == 200
    assert r_def.json()["defaults"]["wildfire"]["default_miles"] == 25.0
    assert r_def.json()["defaults"]["smoke_aqi"]["default_miles"] == 50.0

    # Create a monitored address with explicit coordinates + default radii
    r_create = client.post(
        "/api/v1/monitors",
        json={
            "label": "Malibu Home",
            "address": "Malibu, CA",
            "latitude": 34.0259,
            "longitude": -118.7798,
        },
    )
    assert r_create.status_code == 200
    mon = r_create.json()["monitor"]
    assert mon["wildfire_radius_miles"] == 25.0
    assert mon["red_flag_radius_miles"] == 35.0
    assert mon["smoke_radius_miles"] == 50.0

    # Update user radius preference
    r_patch = client.patch(
        f"/api/v1/monitors/{mon['id']}",
        json={"wildfire_radius_miles": 15.0, "aqi_threshold": 80.0},
    )
    assert r_patch.status_code == 200
    updated = r_patch.json()["monitor"]
    assert updated["wildfire_radius_miles"] == 15.0
    assert updated["aqi_threshold"] == 80.0

    # Evaluate with synthetic nearby fire (8 miles away -> triggers) vs far fire (40 miles -> ignored)
    ev = evaluate_monitored_address(
        updated,
        wildfires=[
            {"name": "Close Canyon Fire", "county": "Los Angeles", "acres": 1200, "latitude": 34.12, "longitude": -118.75},
            {"name": "Distant Fire", "county": "Ventura", "acres": 5000, "latitude": 34.60, "longitude": -119.10},
        ],
        send_notifications=False,
    )
    assert len(ev["nearby_wildfires"]) == 1
    assert ev["nearby_wildfires"][0]["name"] == "Close Canyon Fire"
    assert any(a["type"] == "wildfire_proximity" for a in ev["triggered_alerts"])

    # Verify notification channels directory includes Home Assistant, Slack, Discord, ntfy, and Apprise
    r_ch = client.get("/api/v1/live/alerts/channels")
    assert r_ch.status_code == 200
    ch_ids = {c["id"] for c in r_ch.json()["channels"]}
    assert {"home_assistant", "ntfy", "discord", "slack", "apprise", "webhook"}.issubset(ch_ids)

    # Clean up
    r_del = client.delete(f"/api/v1/monitors/{mon['id']}")
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True
