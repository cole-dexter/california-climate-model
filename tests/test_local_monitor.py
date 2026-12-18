"""Offline point checks, bulletin clocks and delivery idempotence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.main import app
from src.data_ingestion import live_feeds as feeds
from src.db import database as db
from src.utils import address_monitor as monitor, monitor_delivery as delivery
from src.utils.config import config

NOW = datetime(2026, 10, 11, 6, tzinfo=timezone.utc)
POINT = dict(label="Home", latitude=39.5, longitude=-121.5)
MON = dict(id=1, address="Private notes", wildfire_radius_miles=25, aqi_threshold=100, **POINT)


def active(ms=0, key="fire1"):
    return dict(
        incident_id=key,
        name="Test",
        latitude=39.51,
        longitude=-121.51,
        discovery_timestamp_ms=(NOW.timestamp() * 1000) + ms,
        updated_timestamp_ms=NOW.timestamp() * 1000,
    )


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    engine = db._build_engine(f"sqlite:///{tmp_path}/study.db")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    db.init_db()
    monkeypatch.setattr(httpx, "get", Mock(side_effect=httpx.ConnectError("offline")))
    monkeypatch.setattr(httpx, "post", Mock(side_effect=AssertionError("unexpected webhook")))
    monkeypatch.setattr(feeds, "_now", lambda: NOW)
    monkeypatch.setattr(delivery, "_now", lambda: NOW.replace(tzinfo=None))
    monkeypatch.setattr(config, "alert_cooldown_minutes", 60)
    monkeypatch.setattr(
        feeds,
        "fetch_open_meteo_point_weather",
        lambda *a: dict(status="live", current=dict(fwi=3), observed_at=NOW.isoformat()),
    )
    monkeypatch.setattr(feeds, "fetch_open_meteo_air_quality", lambda *a: dict(status="live", us_aqi=0))
    monkeypatch.setattr(feeds, "fetch_calfire_active_incidents", Mock(return_value=dict(status="live", incidents=[])))
    monkeypatch.setattr(
        feeds, "fetch_nifc_active_california_wildfires", Mock(return_value=dict(status="live", incidents=[]))
    )
    monkeypatch.setattr(
        delivery,
        "get_configured_alert_channels",
        lambda: [dict(id="ntfy", configured=True), dict(id="discord", configured=True)],
    )
    yield
    engine.dispose()


def test_point_only_private_and_no_approximate_street(monkeypatch):
    geocode = Mock(side_effect=AssertionError("geocoding precise coordinates"))
    monkeypatch.setattr("src.api.routes.monitors.geocode_california_address", geocode)
    client = TestClient(app)
    assert client.post("/api/v1/monitors", json=POINT).json()["geocode_source"] == "manual_coordinates"
    assert client.post("/api/v1/monitors", json=dict(POINT, longitude=None, address="Malibu")).status_code == 422
    assert client.post("/api/v1/monitors", json=dict(POINT, label="  ")).status_code == 422
    assert not geocode.called
    with pytest.raises(ValueError):
        monitor.geocode_california_address("117 Chico Street, Malibu, CA")


def test_exception_in_one_feed_keeps_incidents_and_shared_sweep(monkeypatch):
    monkeypatch.setattr(feeds, "fetch_open_meteo_point_weather", Mock(side_effect=TimeoutError()))
    feeds.fetch_calfire_active_incidents.return_value["incidents"] = [active()]
    client = TestClient(app)
    for label in ["A", "B"]:
        client.post("/api/v1/monitors", json=dict(POINT, label=label))
    result = client.post("/api/v1/monitors/evaluate-all").json()
    assert result["alerts_triggered"] == result["evaluated"] == 2
    assert all(
        row["feeds"]["weather"]["status"] == "unavailable" and not row["coverage_complete"] for row in result["results"]
    )
    feeds.fetch_calfire_active_incidents.assert_called_once()


def test_old_recently_edited_and_future_reports_are_not_new(monkeypatch):
    monkeypatch.setattr(feeds, "fetch_nws_california_alerts", lambda **kw: dict(status="live", alerts=[]))
    fires = [active(-73 * 3600000), active(1000, "B"), dict(active(0, "C"), discovery_timestamp_ms=None)]
    feeds.fetch_nifc_active_california_wildfires.return_value["incidents"] = fires
    row = monitor.evaluate_monitored_address(MON)
    assert len(row["older_candidates"]) == 3 and not row["triggered_alerts"]
    assert row["status"] == "partial"
    fires.extend([active(-10000, "nearby"), active(-20000, "distinct")])
    row = monitor.evaluate_monitored_address(MON)
    assert len(row["nearby_wildfires"]) == 2
    assert row["triggered_count"] == 2


def response(body, code=200, **headers):
    return httpx.Response(code, json=body, headers=headers, request=httpx.Request("GET", "https://example.org"))


@pytest.mark.parametrize("state", ["current", "upcoming", "expired", "incomplete", "stale", "invalid"])
def test_backup_point_timing_and_no_false_clear(monkeypatch, state):
    a = dict(
        prod_type="Red Flag Warning",
        cap_id="urn:oid:123",
        wfo="KTEST",
        issuance=(NOW - timedelta(hours=3)).isoformat(),
        onset=(NOW + timedelta(hours=3 if state == "upcoming" else -2)).isoformat(),
        expiration=(NOW + timedelta(hours=1)).isoformat(),
        ends=NOW.isoformat() if state == "expired" else None,
    )
    if state == "invalid":
        a["onset"] = "no"
    alt = response(
        dict(features=[dict(attributes=a)] * 2, exceededTransferLimit=state == "incomplete"),
        Age="2000" if state == "stale" else "0",
    )
    fetch = Mock(side_effect=[response({}, 403), alt])
    monkeypatch.setattr(httpx, "get", fetch)
    row = monitor.evaluate_monitored_address(MON)
    assert not row["coverage_complete"]
    assert fetch.call_args.kwargs["params"]["geometry"] == "-121.5000,39.5000"
    assert row["feeds"]["nws"]["status"] == ("unavailable" if state in ["incomplete", "invalid", "stale"] else "live")
    assert row["triggered_count"] == int(state in ("current", "upcoming"))
    if state == "upcoming":
        assert row["triggered_alerts"][0]["type"] == "upcoming_fire_weather"
    assert len(row["nws_upcoming"]) == int(state == "upcoming")
    assert row["status"] != "clear"


def test_channel_retry_and_distinct_events(monkeypatch):
    def channel(**kwargs):
        assert "Private notes" not in str(kwargs)
        name = kwargs["only_channel"]
        return [dict(channel=name, delivered=name == "ntfy" or send.call_count > 2)]

    send = Mock(side_effect=channel)
    monkeypatch.setattr(monitor, "dispatch_homelab_alert", send)
    rows = [active()]
    feeds.fetch_nifc_active_california_wildfires.return_value["incidents"] = rows

    def run(**kwargs):
        return monitor.evaluate_monitored_address(dict(MON, **kwargs), send_notifications=True)

    assert not monitor.evaluate_monitored_address(MON)["notifications_dispatched"]
    assert not run(enabled=False)["notifications_dispatched"]
    assert send.call_count == 0
    assert len(run()["notifications_dispatched"]) == 2
    assert [r["channel"] for r in run()["notifications_dispatched"]] == ["discord"]
    assert len(run()["notifications_suppressed"]) == 2
    with db.get_session() as session:
        history = db.get_recent_alerts(session)
        assert len(history) == 3 and sum(h["delivered"] for h in history) == 2
    rows.append(active(0, "fire2"))
    assert len(run()["notifications_dispatched"]) == 2
    assert len(run(id=2)["notifications_dispatched"]) == 4
    monkeypatch.setattr(delivery, "_now", lambda: (NOW + timedelta(hours=1)).replace(tzinfo=None))
    assert len(run()["notifications_dispatched"]) == 4


def test_concurrent_lease_and_crash_recovery(monkeypatch):
    with ThreadPoolExecutor(max_workers=6) as pool:
        tokens = list(pool.map(lambda _: delivery._claim(1, "f" * 64), range(10)))
    assert sum(t is not None for t in tokens) == 1
    monkeypatch.setattr(delivery, "_now", lambda: (NOW + timedelta(minutes=6)).replace(tzinfo=None))
    assert delivery._claim(1, "f" * 64) is not None


def test_severity_increase_skips_cooldown(monkeypatch):
    monkeypatch.setattr(feeds, "fetch_open_meteo_air_quality", lambda *a: dict(status="live", us_aqi=110))
    send = Mock(side_effect=lambda **kw: [dict(channel=kw["only_channel"], delivered=True)])
    monkeypatch.setattr(monitor, "dispatch_homelab_alert", send)
    for _ in range(2):
        monitor.evaluate_monitored_address(MON, send_notifications=True)
    assert send.call_count == 2
    monkeypatch.setattr(feeds, "fetch_open_meteo_air_quality", lambda *a: dict(status="live", us_aqi=160))
    monitor.evaluate_monitored_address(MON, send_notifications=True)
    assert send.call_count == 4
