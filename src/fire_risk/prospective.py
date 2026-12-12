"""Next-day discovery forecasts, delayed WFIGS verification and station-level historical skill."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from statistics import fmean
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, update

from .. import __version__
from ..climate.models import AtmosphericConditions, GeographicPoint
from ..db.models import DiscoveryForecast as Forecast
from ..utils.config import config
from . import calibration, occurrence
from .fire_indices import evaluate_fire_weather_indices
from .fire_risk_engine import FireRiskEngine

PACIFIC = ZoneInfo("America/Los_Angeles")
DAY = timedelta(days=1)
REPORTING_DELAY = calibration.REPORTING_DELAY
IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/daily.py"
WFIGS = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0/query"
)


def _now():
    return datetime.now(timezone.utc)


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _metrics(pairs):
    """Each scored station-day contributes once to both losses."""
    if not pairs:
        return None
    predicted, seasonal, outcomes = zip(*pairs)
    loss = fmean((p - y) ** 2 for p, y in zip(predicted, outcomes))
    reference = fmean((p - y) ** 2 for p, y in zip(seasonal, outcomes))
    return {
        "n": len(pairs),
        "event_days": sum(outcomes),
        "mean_probability": fmean(predicted),
        "observed_rate": fmean(outcomes),
        "brier": loss,
        "baseline_brier": reference,
        "skill": 1 - loss / reference if reference else None,
    }


@lru_cache(maxsize=1)
def station_skill():
    """Recompute each station's held-out performance without refitting."""
    model, summary, rows, sites = occurrence._load(config.data_dir / "occurrence")
    scores = []
    for station, history in sorted(rows.items()):
        pairs = []
        for day, row in history.items():
            prediction = occurrence.predict_occurrence(
                station,
                date.fromisoformat(day),
                date.fromisoformat(row["weather_day"]),
                model=model,
                **{k: float(row[k]) for k in occurrence.UNITS},
            )
            pairs.append((prediction["probability"], prediction["baseline_probability"], int(row["reports"]) > 0))
        scores.append({**sites[station], **_metrics(pairs)})
    return {
        "start": summary["holdout_start"],
        "end": summary["holdout_end"],
        "stations": scores,
        "excluded": sorted(set(sites) - set(rows)),
    }


def _issued_before_target(row):
    issued_day = row.issued_utc.replace(tzinfo=timezone.utc).astimezone(PACIFIC).date()
    return issued_day == row.target_date - DAY


def _verified_after_delay(row):
    if row.reports is None or row.verified_utc is None:
        return False
    verified_day = row.verified_utc.replace(tzinfo=timezone.utc).astimezone(PACIFIC).date()
    return verified_day >= row.target_date + (REPORTING_DELAY + 1) * DAY


def _experimental_scores(forecasts):
    """Score only the optional estimate saved before the target. Never reconstruct missing estimates."""
    groups = defaultdict(list)
    issued = 0
    for row in forecasts:
        try:
            trial = json.loads(row.inputs_json)["calibration"]
            p = trial["probability"]
            if trial["method"] != calibration.METHOD or type(p) not in (float, int) or not 0 <= p <= 1:
                continue
        except (TypeError, KeyError, ValueError):
            continue
        issued += 1
        if row.reports is None:
            continue
        groups[row.model_sha256, row.network_sha256].append(
            calibration.Scored(
                row.target_date, row.station_id, row.probability, row.baseline_probability, row.reports > 0, p
            )
        )
    scores = []
    if groups:
        try:
            _, sites, evaluation = occurrence._artifacts(config.data_dir / "occurrence")
        except (OSError, KeyError, TypeError, ValueError):
            # Preserve the independent original scorecard if the network cannot be authenticated.
            return None
        for (model, network), rows in groups.items():
            if network != evaluation["sha256"]["stations.csv"]:
                continue
            report = calibration.evaluate(rows, sites, rows[0].day, rows[-1].day, prospective=True)
            # Keep the public scorecard aggregated. No raw forecasts or station-level outcomes.
            report["alert_count"] = len(report.pop("alerts"))
            report.pop("stations")
            report.pop("months")
            scores.append({"model_sha256": model, "network_sha256": network, **report})
    scored = sum(item["n"] for item in scores)
    return {
        "method": calibration.METHOD,
        "issued": issued,
        "scored": scored,
        "pending": issued - scored,
        "groups": scores,
    }


def scorecard(session):
    """Apply the same timing requirements to both scorecards before forming any groups."""
    records = session.scalars(select(Forecast).order_by(Forecast.target_date, Forecast.station_id))
    forecasts = []
    excluded = 0
    groups = defaultdict(list)
    for row in records:
        if not _issued_before_target(row) or (row.reports is not None and not _verified_after_delay(row)):
            excluded += 1
            continue
        forecasts.append(row)
        if row.reports is not None:
            groups[row.model_sha256].append((row.probability, row.baseline_probability, row.reports > 0))
    scored = sum(map(len, groups.values()))
    return {
        "issued": len(forecasts),
        "excluded_timing": excluded,
        "pending": len(forecasts) - scored,
        "scored": scored,
        "first_target": forecasts[0].target_date.isoformat() if forecasts else None,
        "last_target": forecasts[-1].target_date.isoformat() if forecasts else None,
        "delay_days": REPORTING_DELAY,
        "experimental_calibration": _experimental_scores(forecasts),
        "metrics": [{"model_sha256": key, **_metrics(pairs)} for key, pairs in groups.items()],
    }


def _weather(client, ids, end):
    """One year of daily observations for moisture initialization. Ignore all later weather."""
    start = end - 364 * DAY
    params = {"stations": ",".join(s[1:] for s in ids), "network": "CA_ASOS", "format": "csv"}
    for suffix, day in enumerate([start, end], 1):
        params.update({f"year{suffix}": day.year, f"month{suffix}": day.month, f"day{suffix}": day.day})
    data = client.get(IEM, params=params).raise_for_status().text
    history = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(data)):
        sid = "K" + row["station"]
        day = date.fromisoformat(row["day"])
        if sid not in ids or not start <= day <= end:
            continue
        if day in history[sid]:
            raise ValueError("Duplicate IEM observation")
        history[sid][day] = [row[k] for k in ("max_temp_f", "min_rh", "max_wind_speed_kts", "precip_in")]
    if not history:
        raise ValueError("No station records in the IEM response")
    return history


def _inputs(history, end, point, engine):
    """Follow the archive's daily index recurrence, resetting on gaps or bad samples."""
    previous = None
    rain = []
    dry = 0
    for offset in range(364, -1, -1):
        day = end - offset * DAY
        try:
            high, rh, wind, precip = map(float, history[day])
            if not (-40 <= high <= 145 and 0 <= rh <= 100 and 0 <= wind <= 150 and 0 <= precip <= 25):
                raise ValueError
        except (TypeError, KeyError, ValueError):
            previous, dry, rain = None, 0, []
            continue
        temp, ms, mm = (high - 32) * 5 / 9, wind * 1852 / 3600, precip * 25.4
        rain.append(mm)
        dry = 0 if mm >= 0.5 else dry + 1
        weather = AtmosphericConditions(
            temperature=temp,
            humidity=rh,
            pressure=1013.25,
            wind_speed=ms,
            wind_direction=0,
            precipitation=mm / 24,
            cloud_cover=0,
            visibility=16,
            uv_index=0,
        )
        previous = evaluate_fire_weather_indices(
            weather, month=day.month, days_since_rain=dry, previous=previous, rain_24h_mm=mm
        )
    if len(rain) < 11:
        raise ValueError("Fewer than 11 consecutive complete station days")
    risk = engine.assess_fire_risk(
        point, weather, days_since_rain=dry, assessment_time=datetime.combine(end, time()), fire_indices=previous
    )
    return {
        "risk_score": risk.risk_score,
        "vpd_kpa": 0.6108 * math.exp(17.27 * temp / (temp + 237.3)) * (1 - rh / 100),
        "wind_ms": ms,
        "rain_7d_mm": sum(rain[-7:]),
    }


def _correction(session, target, started, sites, hashes):
    """Use only prior same-model outcomes already verified before this issuance started."""
    first, last = calibration.history_window(target)
    prior = session.scalars(
        select(Forecast)
        .where(
            Forecast.target_date.between(first, last),
            Forecast.model_sha256 == hashes["model.json"],
            Forecast.network_sha256 == hashes["stations.csv"],
            Forecast.reports.is_not(None),
            Forecast.verified_utc <= started.replace(tzinfo=None),
        )
        .order_by(Forecast.target_date, Forecast.station_id)
    )
    observations = (
        calibration.Observation(
            row.target_date, row.station_id, row.probability, row.baseline_probability, row.reports > 0
        )
        for row in prior
        if _issued_before_target(row) and _verified_after_delay(row)
    )
    return calibration.Correction(target, observations, sites)


def issue(session, client):
    started = _now()
    today = started.astimezone(PACIFIC).date()
    target, end = today + DAY, today - DAY
    if target.month == 12:
        return {"target": target.isoformat(), "issued": 0, "reason": "December targets are outside the fitted season"}
    directory = config.data_dir / "occurrence"
    model, sites, evaluation = occurrence._artifacts(directory)
    existing = set(session.scalars(select(Forecast.station_id).where(Forecast.target_date == target)))
    remaining = sorted(sid for sid in sites if sid not in existing and f"{sid}_{target.month}" in model["groups"])
    result = {"target": target.isoformat(), "existing": len(existing), "issued": 0, "skipped": {}}
    if not remaining:
        return result
    correction = _correction(session, target, started, sites, evaluation["sha256"])
    history = _weather(client, remaining, end)
    with (directory / "stations.csv").open(encoding="utf-8") as stream:
        points = {
            "K" + row["station"]: GeographicPoint(float(row["lat"]), float(row["lon"]), float(row["elev_m"]))
            for row in csv.DictReader(stream)
        }
    engine = FireRiskEngine()
    for sid in remaining:
        try:
            inputs = _inputs(history[sid], end, points[sid], engine)
            estimate = occurrence.predict_occurrence(sid, target, end, model=model, **inputs)
        except ValueError as exc:
            result["skipped"][sid] = str(exc)
            continue
        now = _now()
        if now.astimezone(PACIFIC).date() != today:
            raise ValueError("Pacific date changed during issuance. Rerun for the next target.")
        metadata = {
            "weather_date": end.isoformat(),
            "weather": inputs,
            "source": IEM,
            "calibration": correction.estimate(sid, estimate["probability"]),
            "engine_version": __version__,
            "source_sha256": _digest({day.isoformat(): v for day, v in history[sid].items()}),
        }
        session.add(
            Forecast(
                station_id=sid,
                target_date=target,
                issued_utc=now.replace(tzinfo=None),
                inputs_json=json.dumps(metadata),
                model_version=model["model_version"],
                model_sha256=evaluation["sha256"]["model.json"],
                network_sha256=evaluation["sha256"]["stations.csv"],
                probability=estimate["probability"],
                baseline_probability=estimate["baseline_probability"],
            )
        )
        result["issued"] += 1
    session.flush()
    return result


def _distance(lat, lon, site):
    a, b = math.radians(lat), math.radians(site["latitude"])
    x = math.sin((a - b) / 2) ** 2
    x += math.cos(a) * math.cos(b) * math.sin(math.radians(lon - site["longitude"]) / 2) ** 2
    return 12742.0176 * math.asin(math.sqrt(x))


def _counts(client, day, sites):
    """Exact Pacific day boundaries including DST. Partial responses cannot score a quiet day."""
    start, end = [datetime.combine(d, time(), PACIFIC).astimezone(timezone.utc) for d in (day, day + DAY)]
    where = (
        "POOState = 'US-CA' AND IncidentTypeCategory = 'WF' AND IsValid=1 AND IsQuarantined=0 "
        f"AND FireDiscoveryDateTime >= TIMESTAMP '{start:%Y-%m-%d %H:%M:%S}' "
        f"AND FireDiscoveryDateTime < TIMESTAMP '{end:%Y-%m-%d %H:%M:%S}'"
    )
    params = {"f": "json", "where": where}
    total = client.get(WFIGS, params={**params, "returnCountOnly": "true"}).raise_for_status().json()
    if not isinstance(total, dict) or "error" in total or type(total.get("count")) is not int or total["count"] < 0:
        raise ValueError("Invalid WFIGS record count")
    count = total["count"]
    payload = (
        client.get(
            WFIGS,
            params={
                **params,
                "outFields": "OBJECTID,IrwinID,FireDiscoveryDateTime,InitialLatitude,InitialLongitude",
                "orderByFields": "OBJECTID ASC",
                "outSR": 4326,
                "returnGeometry": "true",
            },
        )
        .raise_for_status()
        .json()
    )
    if not isinstance(payload, dict) or "error" in payload or not isinstance(payload.get("features"), list):
        raise ValueError("Invalid WFIGS feature collection")
    features = payload["features"]
    if payload.get("exceededTransferLimit") or len(features) != count:
        raise ValueError("Incomplete WFIGS response. Leave forecasts pending.")
    counts, seen, objects = Counter(), set(), set()
    for feature in features:
        data = feature["attributes"]
        oid = data["OBJECTID"]
        if type(oid) is not int or type(data["FireDiscoveryDateTime"]) not in (int, float):
            raise ValueError("Missing WFIGS identity or timestamp")
        timestamp = datetime.fromtimestamp(data["FireDiscoveryDateTime"] / 1000, timezone.utc)
        if not start <= timestamp < end or oid in objects:
            raise ValueError("Duplicate or misdated WFIGS record")
        objects.add(oid)
        identifier = data["IrwinID"] or oid
        if identifier in seen:
            continue
        seen.add(identifier)
        lat, lon = data["InitialLatitude"], data["InitialLongitude"]
        if not lat or not lon:
            pos = feature.get("geometry") or {}
            if not isinstance(pos, dict):
                raise ValueError("Invalid WFIGS geometry")
            lat, lon = pos.get("y"), pos.get("x")
        if (
            type(lat) not in (int, float)
            or type(lon) not in (int, float)
            or not (32 <= lat <= 43 and -126 <= lon <= -113)
        ):
            raise ValueError("WFIGS record lacks a usable location")
        km, sid = min((_distance(lat, lon, site), name) for name, site in sites.items())
        if km <= 40:
            counts[sid] += 1
    return counts, _digest(features)


def verify(session, client):
    """Pair each due forecast once. Failing days remain pending, never coded as negative."""
    today = _now().astimezone(PACIFIC).date()
    due = session.scalars(
        select(Forecast.target_date)
        .where(
            Forecast.reports.is_(None),
            Forecast.target_date <= today - (REPORTING_DELAY + 1) * DAY,
        )
        .distinct()
        .order_by(Forecast.target_date)
    ).all()
    _, sites, evaluation = occurrence._artifacts(config.data_dir / "occurrence")
    verified, failed = 0, {}
    for day in due:
        try:
            counts, digest = _counts(client, day, sites)
        except (KeyError, TypeError, ValueError, httpx.HTTPError, OverflowError) as exc:
            failed[day.isoformat()] = str(exc)
            continue
        pending = session.scalars(select(Forecast).where(Forecast.target_date == day, Forecast.reports.is_(None))).all()
        for row in pending:
            if row.network_sha256 != evaluation["sha256"]["stations.csv"] or row.station_id not in sites:
                failed[day.isoformat()] = "Station network changed"
                continue
            result = session.execute(
                update(Forecast)
                .where(Forecast.target_date == day, Forecast.station_id == row.station_id, Forecast.reports.is_(None))
                .values(reports=counts[row.station_id], verified_utc=_now().replace(tzinfo=None), outcome_sha256=digest)
            )
            verified += result.rowcount
    return {"verified": verified, "pending_errors": failed}
