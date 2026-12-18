"""Point lookup against NOAA's public WatchesWarnings map if the CAP API fails."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx

WWA = "https://mapservices.weather.noaa.gov/eventdriven/rest/services/WWA/watch_warn_adv/MapServer/1/query"
UTC = timezone.utc


def check_http_age(headers, now):
    """A cached response cannot assert current conditions indefinitely."""
    if int(headers.get("Age", 0)) > 900:
        raise ValueError("Cached response older than 15 minutes")
    if headers.get("Date"):
        when = parsedate_to_datetime(headers["Date"])
        if not -timedelta(minutes=5) <= now - when <= timedelta(minutes=15):
            raise ValueError("Stale or future HTTP date")


def bulletin_url(key):
    return "https://api.weather.gov/alerts/" + quote(key, safe=":")


def _stamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("Missing warning time zone")
    return t.astimezone(UTC)


def point_warnings(latitude, longitude, timeout, now):
    """The server intersects point and polygon. Never treat fallback coverage as complete."""
    result = httpx.get(
        WWA,
        params={
            "f": "json",
            "geometryType": "esriGeometryPoint",
            "inSR": 4326,
            "geometry": f"{longitude:.4f},{latitude:.4f}",
            "spatialRel": "esriSpatialRelIntersects",
            "returnGeometry": "false",
            "outFields": "prod_type,cap_id,wfo,issuance,onset,ends,expiration,idp_filedate",
        },
        timeout=timeout,
    )
    result.raise_for_status()
    check_http_age(result.headers, now)
    data = result.json()
    if data.get("error") or data.get("exceededTransferLimit") or not isinstance(data.get("features"), list):
        raise ValueError("Incomplete warning map")
    current, upcoming, seen = [], [], set()
    for feature in data["features"]:
        a = feature["attributes"]
        key = a["cap_id"]
        if not key or not key.startswith("urn:oid:") or not a["prod_type"]:
            raise ValueError("Unidentified bulletin")
        issued, onset, expiry = (_stamp(a[k]) for k in ("issuance", "onset", "expiration"))
        if a.get("ends"):
            expiry = min(expiry, _stamp(a["ends"]))
        if key in seen or not issued <= now < expiry:
            continue
        seen.add(key)
        item = dict(
            id=key,
            event=a["prod_type"],
            issuer="National Weather Service " + (a["wfo"] or ""),
            url=bulletin_url(key),
            onset=onset.isoformat(),
            expires=expiry.isoformat(),
            issued_at=issued.isoformat(),
            geometry=None,
            area_desc=None,
            headline=None,
            severity=None,
            certainty=None,
            urgency=None,
        )
        (current if onset <= now else upcoming).append(item)
    return dict(
        status="live",
        source="NOAA WatchesWarnings map · NWS point feed unavailable",
        supplemental=True,
        fetched_at=now.isoformat(),
        total_alerts=len(current),
        red_flag_warnings=sum(a["event"] == "Red Flag Warning" for a in current),
        alerts=current,
        upcoming=upcoming,
    )
