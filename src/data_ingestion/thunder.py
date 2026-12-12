"""Period-aware National Weather Service thunder forecasts for the dry-hour screen."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import re

import httpx

from .live_feeds import NWS_BASE, _nws_headers, _timestamp

_PERIOD = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def periods(properties, now):
    updated = _timestamp(properties["updateTime"])
    if not timedelta(0) <= now - updated <= timedelta(hours=24):
        return []
    accepted = []
    for row in properties["probabilityOfThunder"]["values"]:
        probability = row.get("value")
        if type(probability) not in (float, int) or not 0 <= probability <= 100:
            continue
        when, _, length = row["validTime"].partition("/")
        match = _PERIOD.fullmatch(length)
        if not match:
            continue
        days, hours, minutes, seconds = (int(x or 0) for x in match.groups())
        start = _timestamp(when)
        end = start + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
        if start < end and end > now - timedelta(hours=1) and start < now + timedelta(hours=25):
            accepted.append(dict(start=start.isoformat(), end=end.isoformat(), thunder_pct=probability))
    return accepted


@lru_cache(maxsize=100)
def _periods(lat, lon, bucket):
    now = datetime.now(timezone.utc)  # The bucket expires cached requests, not forecast issue times.
    source = "NWS probability of thunder"
    try:
        with httpx.Client(timeout=4, headers=_nws_headers()) as client:
            cell = client.get(f"{NWS_BASE}/points/{lat},{lon}").raise_for_status().json()["properties"]
            office, x, y = cell["gridId"], int(cell["gridX"]), int(cell["gridY"])
            if not re.fullmatch("[A-Z]{3}", office):
                raise ValueError("Unknown grid identifier")
            url = f"{NWS_BASE}/gridpoints/{office}/{x},{y}"
            forecast = client.get(url).raise_for_status().json()["properties"]
            intervals = periods(forecast, now)
            if intervals:
                return dict(source=source, status="live", updated=forecast["updateTime"], url=url, periods=intervals)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError, AttributeError, OSError):
        pass
    return dict(source=source, status="unavailable", periods=[])


def thunder_outlook(latitude, longitude):
    return _periods(round(latitude, 4), round(longitude, 4), int(datetime.now(timezone.utc).timestamp()) // 300)
