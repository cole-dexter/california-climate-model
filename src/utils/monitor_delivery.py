"""Per-monitor, per-event and per-channel cooldown with a short crash recovery lease."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import uuid4

from sqlalchemy import delete, update
from sqlalchemy.dialects import postgresql, sqlite

from ..db.database import get_session, init_db, record_alert_event
from ..db.models import MonitorDelivery
from .alerts import get_configured_alert_channels
from .config import config


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _identity(monitor, alert, channel):
    # No address, measurements, changing headline or request time in the identity.
    data = [monitor["id"], monitor.get("created_at"), alert["type"], alert["severity"], alert.get("event_id"), channel]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def _claim(monitor_id, key):
    now = _now()
    token = uuid4().hex
    values = dict(fingerprint=key, monitor_id=monitor_id, token=token, until_utc=now + timedelta(minutes=5))
    with get_session() as session:
        dialect = session.get_bind().dialect.name
        builder = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}[dialect]
        stmt = builder(MonitorDelivery).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[MonitorDelivery.fingerprint],
            set_={"token": token, "until_utc": values["until_utc"]},
            where=MonitorDelivery.until_utc <= now,
        )
        claimed = session.execute(stmt).rowcount == 1
    return token if claimed else None


def _finish(monitor, key, token, channel, alert, delivered, fwi):
    now = _now()
    owner = (MonitorDelivery.fingerprint == key, MonitorDelivery.token == token)
    with get_session() as session:
        if delivered and config.alert_cooldown_minutes:
            session.execute(
                update(MonitorDelivery)
                .where(*owner)
                .values(until_utc=now + timedelta(minutes=config.alert_cooldown_minutes))
            )
        else:
            session.execute(delete(MonitorDelivery).where(*owner))
        session.execute(delete(MonitorDelivery).where(MonitorDelivery.until_utc < now - timedelta(days=1)))
        record_alert_event(
            session,
            station_id=f"ADDR:{monitor['label'][:24]}",
            alert_type=alert["type"],
            severity=alert["severity"],
            message=alert["message"],
            fwi=fwi,
            delivered=delivered,
            channel=channel,
        )


def notify(monitor, alerts, fwi, aqi, dispatch):
    """DB transactions never span a network call. Retry failed channels independently."""
    sent, suppressed = [], []
    channels = [c["id"] for c in get_configured_alert_channels() if c["configured"]]
    if not alerts or not channels or not monitor.get("enabled", True):
        return sent, suppressed
    init_db()
    for alert in alerts:
        for channel in channels:
            key = _identity(monitor, alert, channel)
            token = _claim(monitor["id"], key)
            if token is None:
                suppressed.append(dict(channel=channel, alert_type=alert["type"], reason="cooldown_or_in_progress"))
                continue
            try:
                rows = dispatch(
                    title=f"[{monitor['label']}] {alert['type'].replace('_', ' ').title()}",
                    message=alert["message"],
                    severity=alert["severity"],
                    metadata={
                        "Wildfire Radius": f"{monitor['wildfire_radius_miles']} mi",
                        "FWI": fwi,
                        "US AQI": aqi,
                        "Source": alert.get("source", "Local monitor"),
                    },
                    only_channel=channel,
                    notification_tag=f"ca-climate-{key[:24]}",
                )
                item = next(r for r in rows if r["channel"] == channel)
            except Exception as exc:
                item = dict(channel=channel, delivered=False, error=type(exc).__name__)
            _finish(monitor, key, token, channel, alert, bool(item.get("delivered")), fwi)
            sent.append({**item, "alert_type": alert["type"]})
    return sent, suppressed
