"""Opt-in home checks are separate from the shadow forecast ledger."""

from datetime import datetime, timezone, timedelta
from unittest.mock import Mock

import pytest
from click.testing import CliRunner
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.api.middleware import HomeOriginMiddleware
from src.api.main import app
from src.cli import cli
from src.db import database as db
from src.utils import home_watch as watch

WHEN = datetime(2026, 10, 3, 9, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    engine = db._build_engine(f"sqlite:///{tmp_path}/isolated.db")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(watch, "_now", lambda: WHEN)
    monkeypatch.setattr(watch, "get_configured_alert_channels", lambda: [{"configured": True}])
    rows = [
        dict(
            coverage_complete=False,
            triggered_count=3,
            notifications_suppressed=[{}],
            notifications_dispatched=[dict(delivered=False), dict(delivered=True)],
            address="private",
            latitude=39.876,
        )
    ]
    monkeypatch.setattr(watch, "evaluate_enabled_monitors", Mock(return_value=rows))
    monkeypatch.setattr(watch, "record_window", Mock(return_value={"ledger": "unavailable"}))
    db.init_db()
    yield
    engine.dispose()


def test_home_status_and_expiration(monkeypatch):
    client = TestClient(app)
    assert client.get("/api/v1/monitors/watch").json()["status"] == "no_check"
    counts = watch.sweep(notify=True, interval=300)
    assert counts["evaluated"] == 1 and counts["incomplete"] == 1 and counts["triggered"] == 3
    assert counts["delivered"] == counts["suppressed"] == counts["failed"] == 1
    assert watch.status()["status"] == "recent"
    monkeypatch.setattr(watch, "_now", lambda: WHEN + timedelta(minutes=12))
    r = client.get("/api/v1/monitors/watch")
    assert r.json()["status"] == "stale" and "private" not in r.text and "39.876" not in r.text


@pytest.mark.parametrize("flag", [None, "false", "0", "true", "1"])
def test_delivery_is_opt_in(flag):
    res = CliRunner().invoke(cli, ["home-watch"], env={"HOME_NOTIFY": flag, "HOME_LEDGER": "false"})
    assert res.exit_code == 0, res.output
    watch.evaluate_enabled_monitors.assert_called_once_with(send_notifications=flag in ("true", "1"))
    assert not watch.record_window.called
    assert watch.status()["status"] == "one_time"


def test_ledger_only_no_channels(monkeypatch):
    monkeypatch.setattr(watch, "get_configured_alert_channels", lambda: [])
    assert CliRunner().invoke(cli, ["home-watch", "--notify"]).exit_code == 1
    assert not watch.evaluate_enabled_monitors.called
    watch.run(ledger=True)
    watch.evaluate_enabled_monitors.assert_called_once_with(send_notifications=False)
    watch.record_window.assert_called_once()
    assert CliRunner().invoke(cli, ["home-watch", "--interval", "1"]).exit_code == 2


def test_block_cross_site_reads_writes_and_rebinding():
    local = FastAPI()
    local.add_middleware(HomeOriginMiddleware)
    local.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @local.api_route("/api/data", methods=["GET", "POST"])
    def private():
        return {"result": "ok"}

    c = TestClient(local, base_url="http://localhost:8000")
    url = "/api/data"
    assert c.get(url).status_code == 200
    assert c.post(url, headers={"origin": "null"}).status_code == 403
    assert c.post(url, headers={"origin": "https://other.example"}).status_code == 403
    assert c.get(url, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert c.get(url, headers={"host": "other.example"}).status_code == 400
    assert c.post(url, headers={"origin": "http://localhost:8010"}).status_code == 403
    res = c.post(url, headers={"origin": "http://localhost:8000", "sec-fetch-site": "same-origin"})
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.headers["referrer-policy"] == "no-referrer" and res.headers["x-frame-options"] == "DENY"
