"""Record local receipt of IEM HADS wood probe readings, independently of fuel samples."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

UTC = timezone.utc
SOURCE = "https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py"
SENSOR = "MMIRGZZ"
LIMIT = 2_000_000


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _encode(data) -> bytes:
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _stations(codes):
    if (
        not isinstance(codes, list)
        or not 1 <= len(codes) <= 20
        or any(not isinstance(v, str) or not re.fullmatch(r"[A-Z0-9]{3,8}", v) for v in codes)
    ):
        raise ValueError("Supply one to twenty DCP station codes in uppercase")
    return sorted(set(codes))


def _utc_now():
    return datetime.now(UTC)


def capture(client: httpx.Client, stations: list[str], hours: int = 6) -> dict:
    """Fetch a bounded window ending at the current UTC minute in one request."""
    if not 1 <= hours <= 24:
        raise ValueError("Use a lookback of 1 to 24 hours")
    end = _utc_now().replace(second=0, microsecond=0)
    start = end - timedelta(hours=hours)
    sites = _stations(stations)
    params = dict(
        stations=",".join(sites), sts=start.strftime("%Y-%m-%dT%H:%MZ"), ets=end.strftime("%Y-%m-%dT%H:%MZ"), what="txt"
    )
    buf = bytearray()
    with client.stream("GET", SOURCE, params=params) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(65536):
            if len(buf) + len(chunk) > LIMIT:
                raise ValueError("Oversized HADS response")
            buf.extend(chunk)
        received = _utc_now()
    data = dict(
        source=SOURCE,
        stations=sites,
        start=start.isoformat(),
        end=end.isoformat(),
        received=received.isoformat(),
        response=buf.decode("utf-8"),
        response_sha256=_digest(buf),
    )
    receipt = dict(data, receipt_sha256=_digest(_encode(data)))
    readings(receipt)
    return receipt


def _time(text):
    t = datetime.fromisoformat(text)
    if t.utcoffset() != timedelta():
        raise ValueError("Expected an explicit UTC clock")
    return t


def readings(receipt: dict) -> tuple[datetime, dict]:
    """Return valid times and percentages. An explicit invalid value invalidates that sample."""
    if not isinstance(receipt, dict) or not isinstance(receipt.get("response"), str):
        raise ValueError("Expected a JSON receipt with a response")
    data = receipt.copy()
    check = data.pop("receipt_sha256")
    raw = data["response"].encode()
    if (
        data["source"] != SOURCE
        or len(raw) > LIMIT
        or _digest(raw) != data["response_sha256"]
        or _digest(_encode(data)) != check
    ):
        raise ValueError("Invalid receipt source, size or digest")
    begin, end, received = (_time(data[k]) for k in ("start", "end", "received"))
    if not begin < end <= received or end - begin > timedelta(days=1):
        raise ValueError("Inconsistent receipt clocks")
    sites = _stations(data["stations"])
    rows = csv.DictReader(io.StringIO(data["response"]), strict=True)
    names = rows.fieldnames or []
    if names[:2] != ["station", "utc_valid"] or len(set(names)) != len(names):
        raise ValueError("Expected IEM station and UTC columns")
    values = {}
    for row in rows:
        if None in row or None in row.values() or row["station"] not in sites:
            raise ValueError("Unexpected station or malformed row")
        observed = datetime.strptime(row["utc_valid"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        if not begin <= observed <= end:
            raise ValueError("Observation outside requested interval")
        text = row.get(SENSOR, "").strip()
        if not text:
            continue  # Another variable reported at this hour says nothing about the probe.
        try:
            pct = float(text)
        except ValueError:
            pct = None
        if pct is not None and not 0 < pct <= 100:
            pct = None
        slot = (row["station"], observed)
        if values.setdefault(slot, pct) != pct:
            raise ValueError("Conflicting moisture values at one station and time")
    return received, values


@dataclass
class Edition:
    available: datetime
    payload: bytes
    expires: datetime | None = None

    @property
    def sha256(self):
        return _digest(self.payload)


def history(receipts):
    """Index the first local receipt of each edition, retaining later corrections."""
    versions = {}
    latest = {}
    batches = sorted((readings(rec) for rec in receipts), key=lambda item: item[0])
    prior_time = None
    for received, values in batches:
        if prior_time == received:
            raise ValueError("Receipts require distinct local receipt times")
        prior_time = received
        for (site, observed), value in sorted(values.items()):
            stream = f"{site}.{SENSOR}"
            slot = (stream, observed.isoformat())
            payload = _encode(dict(stream=stream, observed=slot[1], wood_moisture_pct=value))
            previous = latest.get(slot)
            if previous:
                if previous.payload == payload:
                    continue
                previous.expires = received
                del latest[slot]
            if value is None:
                continue
            # Stable across overlapping files. Keep keys within exact spreadsheet integer range.
            key = int(_digest(received.isoformat().encode() + payload)[:12], 16)
            edition = Edition(received, payload)
            if (stream, key) in versions:
                raise ValueError("Duplicate edition key")
            latest[slot] = edition
            versions[stream, key] = edition
    return versions
