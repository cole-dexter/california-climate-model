"""Nearby thermal observations and public report points. Never an all-clear or notification."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import math
from xml.etree.ElementTree import ParseError

import httpx
import numpy as np
from scipy.spatial import cKDTree

from . import environment as env, field_observations as field, live_feeds as feeds
from ..utils.address_monitor import _nearby
from ..utils.config import config

UTC = timezone.utc
POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="heat-watch")
SATELLITES = {"goes": "GOES-18 ABI", **{k: f"{v[0]} VIIRS" for k, v in field.SATELLITES.items()}}
NAMES = {**SATELLITES, "calfire": "CAL FIRE", "nifc": "NIFC candidates"}
LOOKBACK = {"goes": 0.5, **{code: 12 for code in field.SATELLITES}}
SEPARATION_KM = 2.0
MAX_LAG = timedelta(minutes=90)
MAX_PIXELS = 5000


def utcnow():
    return datetime.now(UTC)


@lru_cache(maxsize=8)
def _scene(when):
    # Preserve scene metadata even if no fire pixels pass quality screening.
    for bucket in ("aws", "gcs"):
        try:
            granule = env.granule_at("goes", when, bucket=bucket)
            rows = granule.observations("goes")
            return dict(
                scene=granule.filename,
                end=granule.end.isoformat(),
                published=granule.published.isoformat(),
                retrieved_at=utcnow().isoformat(),
                rows=rows,
            )
        except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, ParseError):
            if bucket == "gcs":
                raise


@lru_cache(maxsize=16)
def _get(code, bucket):
    if code == "goes":
        when = datetime.fromtimestamp(bucket * 300, UTC)
        results = []
        for t in (when, when - timedelta(minutes=5)):
            try:
                result = _scene(t)
                if all(g["scene"] != result["scene"] for g in results):
                    results.append(result)
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, ParseError):
                continue
        return results
    if code in field.SATELLITES:
        return [field._fetch(code, bucket)]
    read = feeds.fetch_calfire_active_incidents if code == "calfire" else feeds.fetch_nifc_active_california_wildfires
    result = read()
    if result.get("status") != "live":
        raise ValueError("No incident response")
    return [dict(retrieved_at=result["fetched_at"], rows=result["incidents"])]


def _pixel(code, row, group, now, received):
    observed = env._instant(row["observed_at"])
    if observed > received:
        raise ValueError("Observation after local receipt")
    if now - observed > timedelta(hours=LOOKBACK[code]):
        return None
    published = None
    if code == "goes":
        published = env._instant(group["published"])
        if not (observed == env._instant(group["end"]) and observed <= published <= received):
            raise ValueError("Invalid GOES clock")
        lat, lon = row["latitude"], row["longitude"]
        values = row["values"]
        if values["fire_mask"] not in (10, 11, 13, 30, 31, 33):
            raise ValueError("Unscreened fire mask")
        power = values.get("frp_mw")
        quality = f"mask {values['fire_mask']}"
    else:
        lat, lon = row["lat"], row["lon"]
        power = row["frp_mw"]
        quality = row["confidence"]
        if quality not in ("high", "nominal"):
            raise ValueError("Unscreened pixel")
    if not (31 <= lat <= 44 and -128 <= lon <= -111) or (power is not None and not 0 <= power <= 1e6):
        raise ValueError("Invalid pixel")
    return dict(
        code=code,
        latitude=float(lat),
        longitude=float(lon),
        observed_at=observed.isoformat(),
        retrieved_at=received.isoformat(),
        published=published.isoformat() if published else None,
        frp_mw=power,
        quality=quality,
    )


def _xyz(row):
    lat = math.radians(row["latitude"])
    lon = math.radians(row["longitude"])
    return np.array([math.cos(lon) * math.cos(lat), math.sin(lon) * math.cos(lat), math.sin(lat)]) * 6371.0088


def clusters(pixels, reports):
    """Newest anchor first. A long chain of pixels cannot merge distinct heat sources."""
    if not pixels:
        return []
    unique = {(p["observed_at"], p["code"], p["latitude"], p["longitude"]): p for p in pixels}
    rows = [unique[k] for k in sorted(unique, reverse=True)[:MAX_PIXELS]]
    times = [env._instant(p["observed_at"]) for p in rows]
    points = np.array([_xyz(p) for p in rows])
    index = cKDTree(points)
    used = set()
    grouped = []
    for i, anchor in enumerate(rows):
        if i in used:
            continue
        nearby = index.query_ball_point(points[i], SEPARATION_KM)
        matching = sorted(j for j in nearby if j not in used and times[i] - times[j] <= MAX_LAG)
        used.update(matching)
        codes = sorted({rows[j]["code"] for j in matching})
        scans = {(rows[j]["code"], times[j]) for j in matching}
        repeated = any(
            max(t for c, t in scans if c == code) - min(t for c, t in scans if c == code) >= timedelta(minutes=3)
            for code in codes
        )
        level = "multiple_satellites" if len(codes) > 1 else "repeated" if repeated else "single_scan"
        # Keep one recent example per satellite, not one vote for each neighboring pixel.
        examples = [next(rows[j] for j in matching if rows[j]["code"] == code) for code in codes]
        group = dict(
            latitude=anchor["latitude"],
            longitude=anchor["longitude"],
            distance_km=anchor["distance_km"],
            oldest=rows[matching[-1]]["observed_at"],
            latest=anchor["observed_at"],
            satellites=codes,
            pixels=len(matching),
            support=level,
            examples=examples,
            nearby_report=None,
        )
        if reports:
            km, idx = min(
                (env._km(anchor["latitude"], anchor["longitude"], r["latitude"], r["longitude"]), j)
                for j, r in enumerate(reports)
            )
            if km <= 3:
                group["nearby_report"] = dict(
                    event_id=reports[idx]["event_id"], name=reports[idx]["name"], distance_km=round(km, 2)
                )
        grouped.append(group)
    return sorted(grouped, key=lambda r: r["distance_km"])


def combine(latitude, longitude, radius_km, groups, now):
    """Run the same screening for live responses and time-stamped offline fixtures."""
    feeds_out = {}
    locations = []
    pixels = []
    for code, name in NAMES.items():
        status = feeds_out[code] = dict(
            name=name,
            status="unavailable",
            retrieved_at=None,
            latest=None,
            matches=None,
            lookback_hours=LOOKBACK.get(code),
        )
        seen = []
        newest = []
        valid = []
        invalid = 0
        for group in groups.get(code, []):
            try:
                received = env._instant(group["retrieved_at"])
                if not timedelta() <= now - received <= timedelta(minutes=12):
                    raise ValueError("Expired source receipt")
                if not isinstance(group["rows"], list):
                    raise ValueError("Unexpected inventory")
                if code == "goes":
                    end = env._instant(group["end"])
                    if not end <= env._instant(group["published"]) <= received or now - end > timedelta(minutes=30):
                        raise ValueError("Stale ABI scene")
                    newest.append(end)
                seen.append(received)
            except (ValueError, TypeError, KeyError, OverflowError):
                invalid += 1
                continue
            for row in group["rows"]:
                try:
                    if code not in SATELLITES:
                        if not (31 <= row["latitude"] <= 44 and -128 <= row["longitude"] <= -111):
                            raise ValueError("Bad incident")
                        if not isinstance(row.get("name"), str) or not row["name"].strip():
                            raise ValueError("Invalid report title")
                        valid.append(dict(row, provider=code))
                        continue
                    p = _pixel(code, row, group, now, received)
                    if p is None:
                        continue
                    newest.append(env._instant(p["observed_at"]))
                    distance = env._km(latitude, longitude, p["latitude"], p["longitude"])
                    if distance <= radius_km:
                        valid.append(dict(p, distance_km=round(distance, 2)))
                except (TypeError, ValueError, KeyError, OverflowError):
                    invalid += 1
        if not seen:
            continue
        if code in SATELLITES:
            pixels.extend(valid)
        else:
            locations.extend(valid)
        state = "limited" if invalid else "received"
        if code in SATELLITES and not newest:
            state = "no_recent_sample"
        status.update(
            retrieved_at=max(seen).isoformat(),
            latest=max(newest).isoformat() if newest else None,
            matches=len(valid) if code in SATELLITES else None,
            status=state,
        )
    reports, older = _nearby(locations, latitude, longitude, radius_km / 1.609344, now)
    for code in ("nifc", "calfire"):
        if feeds_out[code]["status"] != "unavailable":
            feeds_out[code]["matches"] = sum(code in row["providers"] for row in reports)
    groups_out = clusters(pixels, reports)
    truncated = len(pixels) > MAX_PIXELS or len(groups_out) > 60 or len(reports) > 60
    state = (
        "partial" if (older or truncated or any(g["status"] != "received" for g in feeds_out.values())) else "received"
    )
    if all(x["status"] == "unavailable" for x in feeds_out.values()):
        state = "unavailable"
    return dict(
        status=state,
        checked_at=now.isoformat(),
        sources=feeds_out,
        radius_km=radius_km,
        signals=groups_out[:60],
        reports=reports[:60],
        older_candidates=len(older),
        truncated=truncated,
        notifications=False,
        note="Hotspots are unconfirmed. A nearby report may be unrelated. Clouds, overpass gaps and reporting "
        "delays can hide fires. An empty result is never an all-clear.",
        method="Anchor within 2 km and 90 minutes. Proximity to a current incident point within 3 km is shown separately. "
        "GOES scan end and VIIRS acquisition minute are observation times. Source receipt can be later.",
    )


def nearby(latitude, longitude, radius_km=40):
    if not (32 <= latitude <= 42.5 and -125 <= longitude <= -113.5 and 1 <= radius_km <= 150):
        raise ValueError("Invalid point or search radius")
    bucket = int(utcnow().timestamp()) // 300
    jobs = {POOL.submit(_get, code, bucket): code for code in NAMES}
    done, pending = wait(jobs, timeout=min(max(config.live_data_timeout_seconds, 1), 12))
    for j in pending:
        j.cancel()
    groups = {}
    for job in done:
        try:
            groups[jobs[job]] = job.result()
        except Exception:
            # Isolate failed providers and keep URLs and provider errors out of responses.
            continue
    return combine(latitude, longitude, radius_km, groups, utcnow())
