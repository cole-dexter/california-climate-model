"""Before-the-fact local forecast ledger. No monitors, private locations or delivery calls."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import gzip
import json

import httpx
import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sql_insert

from . import local_outlook as local
from .local_discovery import intervals
from .prospective import WFIGS
from ..data_ingestion import blend
from ..db.models import LocalAttempt, LocalRecord

UTC = timezone.utc
DAY = timedelta(days=1)
DELAY = 7
ERRORS = (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, OSError, EOFError)


def _canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _failure(session, target, operation, reason):
    session.add(
        LocalAttempt(
            target=target, attempted_utc=local.utcnow().replace(tzinfo=None), operation=operation, reason=reason
        )
    )
    session.flush()
    return dict(target=target.isoformat(), operation=operation, status=reason)


def _save(session, target, kind, stamp, payload):
    raw = _canonical({"format": 1, "target": target.isoformat(), "kind": kind, "saved": stamp.isoformat(), **payload})
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sql_insert
    with session.begin_nested() as txn:
        result = session.execute(
            insert(LocalRecord)
            .values(
                target=target,
                kind=kind,
                saved_utc=stamp.replace(tzinfo=None),
                sha256=blend.digest(raw),
                payload=gzip.compress(raw, compresslevel=3, mtime=0),
            )
            .on_conflict_do_nothing(index_elements=["target", "kind"])
        )
        if not result.rowcount:
            return dict(target=target.isoformat(), operation=kind, status="existing")
        now = local.utcnow()
        late = now < stamp or (kind == "issue" and now >= intervals(target)[0])
        if late:
            txn.rollback()
    if late:
        return _failure(session, target, kind, "clock_changed")
    return dict(
        target=target.isoformat(), operation=kind, status="saved", sha256=blend.digest(raw), saved=stamp.isoformat()
    )


def read(record):
    raw = gzip.decompress(record.payload)
    if blend.digest(raw) != record.sha256:
        raise ValueError("Damaged outlook record")
    body = json.loads(raw)
    stamp = datetime.fromisoformat(body["saved"])
    if (
        body["kind"] != record.kind
        or body["target"] != record.target.isoformat()
        or body["format"] != 1
        or stamp != record.saved_utc.replace(tzinfo=UTC)
    ):
        raise ValueError("Outlook row does not match the record")
    start = intervals(record.target)[0]
    if record.kind == "issue":
        local.cycle_clocks(body["source"], record.target, stamp)
        if stamp >= start or blend.digest(body["bulletin"].encode("ascii")) != body["source"]["selected_sha256"]:
            raise ValueError("Invalid issue clock or weather payload")
    elif record.kind != "outcome" or stamp < start + (DELAY + 1) * DAY:
        raise ValueError("Invalid verification date")
    return body


def issue(session):
    """Freeze the first successful statewide outlook strictly before 12 UTC. No date override."""
    started = local.utcnow()
    target = started.date()
    if session.get(LocalRecord, (target, "issue")) is not None:
        return dict(target=target.isoformat(), operation="issue", status="existing")
    start = intervals(target)[0]
    if not blend.cycle_at(target) <= started < start:
        return _failure(session, target, "issue", "outside_issue_window")
    try:
        model = local.model()
        meta, _, raw = blend.read_bulletin(target, model.stations)
        if blend.digest(raw) != meta["selected_sha256"]:
            raise ValueError("NBS digest mismatch")
        records = blend.unpack(raw, target, model.stations)
        predictions = model.predict(target, records)
        if predictions is None:
            return _failure(session, target, "issue", "no_stations")
        payload = dict(
            source=meta,
            bulletin=raw.decode("ascii"),
            version=model.version,
            model_sha256=local.MODEL_SHA256,
            grid_tiles=len(model.indices),
            tiles=predictions["tiles"].tolist(),
            **{k: predictions[k]["hourly"].tolist() for k in local.MODELS},
        )
        stamp = local.utcnow()
        local.cycle_clocks(meta, target, stamp)
        if not started <= stamp < start:
            return _failure(session, target, "issue", "late_finish")
        result = _save(session, target, "issue", stamp, payload)
        if result["status"] == "saved":
            result.update(supported=len(payload["tiles"]), abstained=payload["grid_tiles"] - len(payload["tiles"]))
        return result
    except ERRORS:
        return _failure(session, target, "issue", "source_or_model_unavailable")


def observations(client, target):
    """Require two identical ID inventories bracketing the records. Treat statewide silence as unknown."""
    start = intervals(target)[0]
    end = start + DAY
    where = (
        "POOState = 'US-CA' AND IncidentTypeCategory = 'WF' AND IsValid=1 AND IsQuarantined=0 "
        f"AND FireDiscoveryDateTime >= TIMESTAMP '{start:%Y-%m-%d %H:%M:%S}' "
        f"AND FireDiscoveryDateTime < TIMESTAMP '{end:%Y-%m-%d %H:%M:%S}'"
    )

    def query(**opts):
        doc = client.get(WFIGS, params=dict(where=where, f="json", **opts)).raise_for_status().json()
        if not isinstance(doc, dict) or "error" in doc or doc.get("exceededTransferLimit"):
            raise ValueError("Partial WFIGS response")
        return doc

    def inventory():
        ids = query(returnIdsOnly="true")["objectIds"]
        if not isinstance(ids, list) or not ids or any(type(k) is not int for k in ids) or len(set(ids)) != len(ids):
            raise ValueError("Empty or changing inventory")
        return sorted(ids)

    ids = inventory()
    feats = query(
        outFields="OBJECTID,IrwinID,FireDiscoveryDateTime,InitialLatitude,InitialLongitude",
        returnGeometry="true",
        outSR=4326,
        orderByFields="OBJECTID ASC",
    )["features"]
    if not isinstance(feats, list) or len(feats) != len(ids) or ids != inventory():
        raise ValueError("Incomplete inventory")
    seen = set()
    counts = defaultdict(lambda: [0] * 24)
    outside = 0
    for oid, feature in zip(ids, feats):
        a = feature["attributes"]
        if (
            type(a["OBJECTID"]) is not int
            or oid != a["OBJECTID"]
            or type(a["FireDiscoveryDateTime"]) not in (float, int)
        ):
            raise ValueError("Bad incident identity")
        when = datetime.fromtimestamp(a["FireDiscoveryDateTime"] / 1000, UTC)
        if not start <= when < end:
            raise ValueError("Discovery outside target")
        identity = str(a["IrwinID"] or "obj" + str(oid)).lower()
        if identity in seen:
            continue
        seen.add(identity)
        lat, lon = a["InitialLatitude"], a["InitialLongitude"]
        if not lat or not lon:
            pos = feature["geometry"]
            lat, lon = pos["y"], pos["x"]
        if not (type(lat) in (float, int) and type(lon) in (float, int) and 31 <= lat <= 43 and -126 <= lon <= -113):
            raise ValueError("Bad incident position")
        tile = local.tile_xy(lat, lon)[0]
        if tile is None:
            outside += 1
            continue
        counts[str(tile)][(when - start) // timedelta(hours=1)] += 1
    return dict(
        source=WFIGS,
        where=where,
        ids_sha256=blend.digest(_canonical(ids)),
        inventory_sha256=blend.digest(_canonical(feats)),
        objects=len(ids),
        reports=len(seen),
        counts=dict(counts),
        outside=outside,
    )


def verify(session, client, *, limit=14):
    """A changed query, partial download or corrupt issue leaves that date unscored."""
    now = local.utcnow()
    issued = set(session.scalars(select(LocalRecord.target).where(LocalRecord.kind == "issue")))
    done = set(session.scalars(select(LocalRecord.target).where(LocalRecord.kind == "outcome")))
    due = [t for t in sorted(issued - done) if now >= intervals(t)[0] + (DELAY + 1) * DAY]
    retries = dict(
        session.execute(
            select(LocalAttempt.target, LocalAttempt.attempted_utc)
            .where(LocalAttempt.operation == "outcome")
            .order_by(LocalAttempt.attempted_utc)
        ).all()
    )
    due.sort(key=lambda d: retries.get(d, datetime.min))
    results = []
    for target in due[:limit]:
        row = session.get(LocalRecord, (target, "issue"))
        try:
            read(row)
            obs = observations(client, target)
            saved = local.utcnow()
            if saved < now:
                raise ValueError("Clock changed")
            results.append(_save(session, target, "outcome", saved, dict(obs, issue_sha256=row.sha256)))
        except ERRORS:
            results.append(_failure(session, target, "outcome", "pending_review"))
    return dict(due=len(due), deferred=len(due) - len(results), results=results)


def _cost(prob, event):
    return np.square(prob - event).sum()


def _pair(issue, outcome):
    tiles = issue["tiles"]
    n = len(tiles)
    if not 0 < n <= issue["grid_tiles"] or len(set(tiles)) != n:
        raise ValueError("Invalid issue support")
    counts = np.asarray([outcome["counts"].get(str(tile), [0] * 24) for tile in tiles])
    if counts.shape != (n, 24) or not np.issubdtype(counts.dtype, np.integer) or (counts < 0).any():
        raise ValueError("Invalid outcome")
    event = counts.sum(axis=1) > 0
    sums = Counter(
        tiles=n,
        events=int(event.sum()),
        reports=int(counts.sum()),
        abstentions=issue["grid_tiles"] - n,
        excluded_reports=outcome["reports"] - int(counts.sum()),
    )
    for k in local.MODELS:
        hourly = np.asarray(issue[k])
        if hourly.shape != (n, 24) or not (np.isfinite(hourly) & (hourly >= 0) & (hourly < 1)).all():
            raise ValueError("Invalid probabilities")
        daily = -np.expm1(np.log1p(-hourly).sum(axis=1))
        sums[k + "_sum"] = float(daily.sum())
        sums[k + "_daily"] = float(_cost(daily, event))
        sums[k + "_hourly"] = float(_cost(hourly, counts > 0))
    return sums


def report(session):
    """Only pairs with identical issue hashes and valid clocks, separated by model version."""
    groups = defaultdict(Counter)
    statuses = Counter()
    issues = list(
        session.scalars(select(LocalRecord.target).where(LocalRecord.kind == "issue").order_by(LocalRecord.target))
    )
    for day in issues:
        row = session.get(LocalRecord, (day, "issue"))
        outcome = session.get(LocalRecord, (day, "outcome"))
        try:
            issue = read(row)
            if not outcome:
                due = intervals(day)[0] + (DELAY + 1) * DAY
                statuses["due" if local.utcnow() >= due else "maturing"] += 1
                continue
            body = read(outcome)
            if body["issue_sha256"] != row.sha256:
                raise ValueError("Different issue")
            group = groups[issue["model_sha256"]]
            group.update(_pair(issue, body))
            group["days"] += 1
            statuses["verified"] += 1
        except ERRORS:
            statuses["invalid"] += 1
    scores = []
    for digest, sums in groups.items():
        n = sums["tiles"]
        if n:
            scores.append(
                dict(
                    model_sha256=digest,
                    days=sums["days"],
                    tile_days=n,
                    abstentions=sums["abstentions"],
                    event_days=sums["events"],
                    observed=sums["events"] / n,
                    reports=sums["reports"],
                    excluded_reports=sums["excluded_reports"],
                    **{
                        k: dict(
                            mean=sums[k + "_sum"] / n,
                            brier=sums[k + "_daily"] / n,
                            hourly_brier=sums[k + "_hourly"] / (24 * n),
                        )
                        for k in local.MODELS
                    },
                )
            )
    attempts = list(session.execute(select(LocalAttempt.target, LocalAttempt.reason)))
    latest = local.utcnow()
    first = min(issues + [d for d, _ in attempts], default=None)
    through = (latest - timedelta(hours=12)).date()
    missed = max(0, (through - first).days + 1 - sum(d <= through for d in issues)) if first else 0
    return dict(
        issues=len(issues),
        statuses=dict(statuses),
        start=str(first) if first else None,
        missed_through=str(through),
        missed_dates=missed,
        failed_attempts=dict(Counter(r for _, r in attempts)),
        scores=scores,
        verification_delay_days=DELAY,
        note="Only forecasts saved before 12 UTC are eligible. Pending days have no observed score.",
    )
