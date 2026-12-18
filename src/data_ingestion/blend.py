"""Verified 06 UTC NOAA National Blend short-range text forecasts.

The station roster is fixed. A changed file layout, product cycle, invalid record
or missing value must never silently substitute a different site or time.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Collection

import httpx
import numpy as np

from . import product_cache

UTC = timezone.utc
ROOT = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"
# 2021–26 NBS text places the California K stations within this range.
FIRST, LAST = 10_200_000, 23_999_999
HEAD = re.compile(rb"^ (K[A-Z0-9]{3}) +NBM +(?:V[\d.]+ +)?NBS GUIDANCE +(\d+/\d+/\d{4}) +0600 UTC *$", re.M)
KEYS = ("TMP", "DPT", "WSP", "GST", "WDR", "P06", "Q06", "T03")
RANGES = ((-80, 150), (-110, 105), (0, 200), (0, 250), (0, 36), (0, 100), (0, 998), (0, 100))
MISSING = -32768


def _utcnow():
    return datetime.now(UTC)


def cycle_at(day):
    return datetime(day.year, day.month, day.day, 6, tzinfo=UTC)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def blocks(raw: bytes, day: date, stations: Collection[str]) -> dict[str, bytes]:
    """Match full headers. Require the expected date, unique ID and a complete T06 line."""
    selected = {}
    for match in HEAD.finditer(raw):
        key = match[1].decode()
        if key not in stations:
            continue
        start = match.start()
        end = raw.find(b"\n T06 ", match.end(), start + 2900)
        if end == -1:
            continue
        end = raw.find(b"\n", end + 1)
        if end == -1:
            continue
        month, d, year = (int(s) for s in match[2].split(b"/"))
        if day != date(year, month, d) or key in selected:
            raise ValueError("Conflicting NBS station or cycle")
        selected[key] = raw[start : end + 1]
    return selected


def series(block: bytes) -> np.ndarray:
    """Return site fields from forecast hours 06 to 54 on a 3-hour grid.

    Six-hour amounts/probabilities remain missing between their valid endpoints.
    Keep fixed widths. Adjacent temperatures can appear as '106109'.
    """
    lines = {}
    for raw in block.splitlines()[1:]:
        key = raw[1:4].decode("ascii")
        if key in lines:
            raise ValueError("Duplicate NBS row")
        lines[key] = raw
    result = np.full((len(KEYS), 17), MISSING, dtype=np.int16)
    for key in ("UTC", "FHR", *KEYS):
        row = lines.get(key, b"")
        if len(row) < 56:
            raise ValueError(f"Missing or truncated NBS {key}")
        step = 2 if key in ("P06", "Q06") else 1
        values = [int(row[i : i + 3]) for i in range(5, 56, 3 * step)]
        if key in ("FHR", "UTC"):
            hours = range(6, 55, 3)
            if values != (list(hours) if key == "FHR" else [(h + 6) % 24 for h in hours]):
                raise ValueError("Inconsistent NBS lead times")
        else:
            k = KEYS.index(key)
            low, high = RANGES[k]
            if min(values) < low or max(values) > high:
                raise ValueError(f"Invalid NBS {key}")
            result[k, ::step] = values
    return result


def unpack(raw: bytes, day: date, stations: Collection[str]) -> dict[str, np.ndarray]:
    valid = {}
    for key, block in blocks(raw, day, set(stations)).items():
        try:
            valid[key] = series(block)
        except ValueError:
            # One missing record is not a statewide outage.
            continue
    if not valid:
        raise ValueError("No usable NBS guidance")
    return valid


def url(day):
    return f"{ROOT}/blend.{day:%Y%m%d}/06/text/blend_nbstx.t06z"


def download(day: date, stations: Collection[str], *, timeout=22):
    """Receive and validate one bounded byte range. Public download sends no location."""
    started = _utcnow()
    cycle = cycle_at(day)
    if cycle > started:
        raise ValueError("Forecast cycle is in the future")
    requested = f"bytes={FIRST}-{LAST}"
    with httpx.stream(
        "GET", url(day), headers={"Range": requested, "Accept-Encoding": "identity"}, timeout=timeout
    ) as r:
        r.raise_for_status()
        interval = r.headers.get("Content-Range", "")
        if r.status_code != 206 or not interval.startswith(f"bytes {FIRST}-{LAST}/"):
            raise ValueError("NBS byte range was not honored")
        stamp = parsedate_to_datetime(r.headers.get("Last-Modified", ""))
        if stamp.tzinfo is None:
            raise ValueError("NBS publication time zone missing")
        stamp = stamp.astimezone(UTC)
        payload = bytearray()
        for chunk in r.iter_bytes(256 * 1024):
            payload.extend(chunk)
            if len(payload) > LAST - FIRST + 1:
                raise ValueError("Oversized NBS response")
        received = _utcnow()
        if len(payload) != LAST - FIRST + 1 or not cycle <= stamp <= received or received < started:
            raise ValueError("NBS receipt time or length invalid")
        items = blocks(bytes(payload), day, set(stations))
        sub = b"".join(items[key] for key in sorted(items))
        meta = dict(
            source=url(day),
            cycle=cycle.isoformat(),
            published=stamp.isoformat(),
            requested=started.isoformat(),
            received=received.isoformat(),
            etag=r.headers.get("ETag"),
            byte_range=interval,
            range_sha256=digest(payload),
            selected_sha256=digest(sub),
        )
    if not sub:
        raise ValueError("No matching station in the NBS product")
    return meta, sub


_LOCK = threading.Lock()
_cached = None


def read_cycle(day: date, stations: Collection[str]):
    return read_bulletin(day, stations)[:2]


def saved_cycle(day: date, stations: Collection[str]):
    """Look only on this server. Never start a new download for a partial window."""
    return read_bulletin(day, stations, cached_only=True)[:2]


def read_bulletin(day: date, stations: Collection[str], *, cached_only=False):
    """Share a verified bulletin and its original clocks through the last valid endpoint."""
    global _cached
    roster = tuple(sorted(stations))
    key = ("nbm-nbs-v1", day.isoformat(), roster)
    with _LOCK:
        now = _utcnow()
        cycle = cycle_at(day)
        end = cycle + timedelta(hours=54)
        if not cycle <= now < end:
            raise ValueError("NBS cycle is outside its validity period")
        if _cached and _cached[0] == key and _cached[1] <= now < end:
            return _cached[2]
        doc = product_cache.read(key)
        if doc:
            try:
                header, sub = gzip.decompress(doc).split(b"\n", 1)
                meta = json.loads(header)
                receipt = datetime.fromisoformat(meta["received"])
                requested = datetime.fromisoformat(meta["requested"])
                posted = datetime.fromisoformat(meta["published"])
                if (
                    meta["cycle"] == cycle_at(day).isoformat()
                    and meta["source"] == url(day)
                    and cycle <= posted <= cycle + timedelta(hours=6)
                    and posted <= receipt <= now
                    and cycle <= requested <= receipt
                    and digest(sub) == meta["selected_sha256"]
                ):
                    result = (meta, unpack(sub, day, roster), sub)
                    _cached = (key, now, result)
                    return result
            except (OSError, EOFError, ValueError, TypeError, KeyError):
                pass
        if cached_only:
            raise ValueError("No saved NBS bulletin")
        meta, sub = download(day, roster)
        now = _utcnow()
        if now >= end or datetime.fromisoformat(meta["published"]) > cycle + timedelta(hours=6):
            raise ValueError("Late or expired NBS bulletin")
        result = (meta, unpack(sub, day, roster), sub)
        ttl = (end - now).total_seconds()
        product_cache.write(key, gzip.compress(json.dumps(meta).encode() + b"\n" + sub, mtime=0), ttl)
        _cached = (key, now, result)
        return result
