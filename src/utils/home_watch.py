"""Opt-in home monitor process. Forecast experiments and notification inputs stay separate."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import time

import httpx
from sqlalchemy.exc import SQLAlchemyError

from ..db.database import get_session, init_db
from ..db.models import MonitorHeartbeat
from ..fire_risk import local_archive
from .address_monitor import evaluate_enabled_monitors
from .alerts import get_configured_alert_channels


def _now():
    return datetime.now(timezone.utc)


def status():
    init_db()
    with get_session() as session:
        record = session.get(MonitorHeartbeat, 1)
        if record is None:
            return dict(status="no_check", last_check=None)
        summary = json.loads(record.summary)
        saved = record.completed_utc.replace(tzinfo=timezone.utc)
        delta = _now() - saved
        interval = summary["interval_seconds"]
        if delta < timedelta() or interval and delta > timedelta(seconds=2 * interval + 60):
            state = "stale"
        elif not interval:
            state = "one_time"
        else:
            state = "recent"
        return dict(status=state, last_check=saved.isoformat(), **summary)


def sweep(*, notify=False, interval=0):
    """One delivery pass. Only the public-incident and point-monitor evaluators can dispatch."""
    init_db()
    channels = sum(row["configured"] for row in get_configured_alert_channels())
    if notify and not channels:
        raise ValueError("Configure a delivery channel before enabling notifications")
    rows = evaluate_enabled_monitors(send_notifications=notify)
    delivered = [d for r in rows for d in r["notifications_dispatched"]]
    summary = dict(
        interval_seconds=interval,
        notifications=notify,
        configured_channels=channels,
        evaluated=len(rows),
        incomplete=sum(not r["coverage_complete"] for r in rows),
        triggered=sum(r["triggered_count"] for r in rows),
        suppressed=sum(len(r["notifications_suppressed"]) for r in rows),
        delivered=sum(bool(d["delivered"]) for d in delivered),
        failed=sum(not d["delivered"] for d in delivered),
    )
    saved = _now().replace(tzinfo=None)
    with get_session() as session:
        session.merge(MonitorHeartbeat(id=1, completed_utc=saved, summary=json.dumps(summary)))
    return summary


def record_window(verify=True):
    """Optional shadow record. Never call delivery code on a model result."""
    now = _now()
    output = {}
    if 7 <= now.hour < 12:
        with get_session() as session:
            output["issue"] = local_archive.issue(session)
    if verify:
        with get_session() as session, httpx.Client(timeout=20) as client:
            output["verification"] = local_archive.verify(session, client, limit=2)
    return output


def run(*, interval=0, notify=False, ledger=False, emit=print):
    if interval and not 300 <= interval <= 86400:
        raise ValueError("Use a polling interval between 300 and 86400 seconds")
    next_verification = 0.0
    while True:
        try:
            report = sweep(notify=notify, interval=interval)
            if ledger:
                try:
                    due = time.monotonic() >= next_verification
                    report["ledger"] = record_window(due)
                    if due:
                        next_verification = time.monotonic() + 3600
                except (SQLAlchemyError, OSError, ValueError, httpx.HTTPError):
                    report["ledger"] = {"status": "unavailable"}
            emit(json.dumps(dict(completed=_now().isoformat(), **report), allow_nan=False))
        except (SQLAlchemyError, OSError, httpx.HTTPError):
            if not interval:
                raise
            emit(json.dumps(dict(attempted=_now().isoformat(), status="failed")))
        if not interval:
            return
        time.sleep(interval)
