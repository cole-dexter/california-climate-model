"""Independent, time-bounded station and satellite observations for the Evidence view."""

from __future__ import annotations

import csv
import io
import json
import math
from concurrent.futures import wait
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import httpx

from ..utils.config import config
from .environment import FIRMS, UTC, SOURCES as ENV_SOURCES, _remote_weather, _instant, _km, _POOL, _read

AWDB = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/"
STATIONS = AWDB + "stations"
SNOTEL = AWDB + "data"
SITE_PARAMS = {"stationTriplets": "*:CA:SNTL"}
DATA_PARAMS = dict(SITE_PARAMS, elements="TOBS", duration="HOURLY", beginDate="-6", endDate="0")
# FIRMS Collection 2 near-real-time regional CSVs, accessible without a MAP_KEY.
SATELLITES = {
    "N20": ("NOAA-20", FIRMS),
    "N21": ("NOAA-21", FIRMS.replace("noaa-20", "noaa-21").replace("J1_", "J2_")),
    "N": ("Suomi NPP", FIRMS.replace("noaa-20", "suomi-npp").replace("J1_", "SUOMI_")),
}
SOURCES = {
    "raws": ENV_SOURCES["raws"],
    "snotel": ("NRCS SNOTEL", str(httpx.URL(SNOTEL, params=DATA_PARAMS)), 4),
    **{code: ("FIRMS · " + name, url, 24) for code, (name, url) in SATELLITES.items()},
}
ARCHIVE = "field_observations/archive.json"


def _position(lat, lon):
    y, x = float(lat), float(lon)
    if not (31 <= y <= 43.2 and -126.5 <= x <= -112):
        raise ValueError("Outside California search region")
    return dict(lat=round(y, 6), lon=round(x, 6))


def _elevation(ft):
    try:
        if -1000 <= float(ft) <= 15000:
            return round(float(ft) * 0.3048)
    except (TypeError, ValueError):
        pass
    return None


def _raws(reports):
    rows = []
    for row in reports:
        v = row["values"]
        rows.append(
            dict(
                kind="station",
                name=row["name"],
                site=row["site"],
                operator="NWS",
                observed_at=row["observed_at"],
                lat=row["latitude"],
                lon=row["longitude"],
                temperature_c=v.get("temperature_c"),
                humidity_pct=v.get("humidity_pct"),
                direction_deg=v.get("wind_direction_deg"),
                wind_ms=v.get("wind_speed_ms"),
                gust_ms=v.get("wind_gust_ms"),
                elevation_m=v.get("elevation_m"),
                url=row["url"],
            )
        )
    return rows


def _snotel(sites, data):
    locations = {r["stationTriplet"]: r for r in sites if r["networkCode"] == "SNTL" and r["stateCode"] == "CA"}
    stations = {}
    for series in data:
        try:
            key = series["stationTriplet"]
            site = locations[key]
            # AWDB reports station-local standard time, independent of DST.
            zone = timezone(timedelta(hours=float(site["dataTimeZone"])))
            for sensor in series["data"]:
                meta = sensor["stationElement"]
                if (meta["elementCode"], meta["durationName"], meta["storedUnitCode"]) != ("TOBS", "HOURLY", "degF"):
                    continue
                for entry in sensor["values"]:
                    value = entry.get("value")
                    if type(value) not in (int, float) or not -90 <= value <= 145:
                        continue
                    stamp = datetime.strptime(entry["date"], "%Y-%m-%d %H:%M").replace(tzinfo=zone).astimezone(UTC)
                    stations[(key, stamp)] = dict(
                        kind="station",
                        name=site["name"],
                        site=key,
                        operator="NRCS",
                        observed_at=stamp.isoformat(),
                        elevation_m=_elevation(site["elevation"]),
                        temperature_c=round((value - 32) * 5 / 9, 3),
                        **_position(site["latitude"], site["longitude"]),
                    )
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
    if not stations:
        raise ValueError("No usable SNOTEL data")
    return list(stations.values())


def _firms(code, raw):
    data = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required = {"latitude", "longitude", "acq_date", "acq_time", "satellite", "confidence", "frp", "scan", "track"}
    if not required.issubset(data.fieldnames or []):
        raise ValueError("Unexpected VIIRS columns")
    pixels = {}
    for row in data:
        try:
            satellite = row["satellite"]
            if satellite != code and not (code == "N" and satellite in ("NPP", "Suomi NPP", "SNPP")):
                continue
            confidence = {"h": "high", "n": "nominal"}.get(row["confidence"].lower(), row["confidence"].lower())
            # NRT rows can lack a classification. Even an accepted pixel is only a thermal anomaly.
            if confidence not in {"high", "nominal"} or row.get("type", "0") != "0":
                continue
            loc = _position(row["latitude"], row["longitude"])
            stamp = datetime.strptime(row["acq_date"] + row["acq_time"].zfill(4), "%Y-%m-%d%H%M").replace(tzinfo=UTC)
            power, scan, track = float(row["frp"]), float(row["scan"]), float(row["track"])
            if not (0 <= power <= 1e6 and 0 < scan <= 5 and 0 < track <= 5):
                continue
            pixels[(stamp, loc["lat"], loc["lon"])] = dict(
                kind="detection",
                name=SATELLITES[code][0] + " VIIRS",
                observed_at=stamp.isoformat(),
                confidence=confidence,
                frp_mw=power,
                scan_km=scan,
                track_km=track,
                **loc,
            )
        except (TypeError, KeyError, ValueError, OverflowError, AttributeError):
            continue
    return list(pixels.values())


@lru_cache(maxsize=2)
def _sites(day):
    return json.loads(_read(STATIONS, **SITE_PARAMS))


@lru_cache(maxsize=15)
def _fetch(code, bucket, *location):
    if code == "raws":
        rows = _raws(_remote_weather(*location, bucket))
    elif code == "snotel":
        rows = _snotel(_sites(bucket // 288), json.loads(_read(SNOTEL, **DATA_PARAMS)))
    else:
        rows = _firms(code, _read(SATELLITES[code][1]))
    return {"retrieved_at": datetime.now(UTC).isoformat(), "rows": rows}


def _live(now, lat, lon, radius):
    jobs = {
        _POOL.submit(_fetch, k, int(now.timestamp()) // 300, *((lat, lon, radius) if k == "raws" else ())): k
        for k in SOURCES
    }
    done, pending = wait(jobs, timeout=min(config.live_data_timeout_seconds, 7.0))
    for job in pending:
        job.cancel()
    groups = {}
    for job in done:
        try:
            groups[jobs[job]] = job.result()
        except (OSError, httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, OverflowError, csv.Error):
            continue
    return groups


def _select(group, code, lat, lon, radius, cutoff):
    latest = {}
    _, _, hours = SOURCES[code]
    expired = 0
    for p in group["rows"]:
        stamp = _instant(p["observed_at"])
        age = (cutoff - stamp).total_seconds() / 60
        if age < 0 or not (31 <= p["lat"] <= 43.2 and -126.5 <= p["lon"] <= -112):
            continue
        if not all(math.isfinite(v) for v in p.values() if isinstance(v, float)):
            continue
        distance = _km(lat, lon, p["lat"], p["lon"])
        if distance > radius:
            continue
        if age > hours * 60:
            expired += 1
            continue
        key = p.get("site") or (p["lat"], p["lon"], stamp)
        if key not in latest or stamp > _instant(latest[key]["observed_at"]):
            latest[key] = dict(p, source=code, distance_km=round(distance, 2), age_minutes=round(age, 1))
    return sorted(latest.values(), key=lambda row: (row["distance_km"], row["age_minutes"])), expired


def field_observations(latitude, longitude, radius_km=75, live=False):
    if live:
        groups = _live(datetime.now(UTC), latitude, longitude, radius_km)
        cutoff = datetime.now(UTC)
    else:
        try:
            archive = json.loads((config.data_dir / ARCHIVE).read_text(encoding="utf-8"))
            cutoff = _instant(archive["as_of"])
            groups = archive["feeds"]
            if not isinstance(groups, dict):
                raise ValueError("Expected a feed dictionary")
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            groups, cutoff = {}, None
    sources, observations = [], []
    for code, (name, url, hours) in SOURCES.items():
        missing, group = False, groups.get(code)
        try:
            if _instant(group["retrieved_at"]) > cutoff:
                raise ValueError("Feed was retrieved after the query time")
            found, expired = _select(group, code, latitude, longitude, radius_km, cutoff)
        except (TypeError, KeyError, ValueError, OverflowError):
            found, expired, missing = [], 0, True
        selected = found[: 160 if code in SATELLITES else 80]
        status = "unavailable" if missing else "available" if found else "stale" if expired else "empty"
        sources.append(
            dict(
                id=code,
                name=name,
                url=url,
                max_age_hours=hours,
                status=status,
                count=len(selected),
                matching=len(found),
                retrieved_at=None if missing else group["retrieved_at"],
            )
        )
        observations.extend(selected)
    return dict(
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        mode="live" if live else "archive",
        as_of=cutoff.isoformat() if cutoff else None,
        sources=sources,
        observations=sorted(observations, key=lambda p: p["distance_km"]),
    )
