"""
Address geocoding (free zero-key OpenStreetMap Nominatim with offline fallback),
great-circle proximity math, incident-specific default alert radii, and
live threat evaluation for monitored California addresses.
"""

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import httpx

from .. import __version__
from .alerts import RISK_ORDER, dispatch_homelab_alert
from .monitor_delivery import notify
from .logging import ClimateModelLogger

logger = ClimateModelLogger("address_monitor")

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = f"california-climate-model/{__version__} (https://github.com/cole-dexter/california-climate-model)"

# Incident-specific recommended default monitoring radii (miles)
INCIDENT_DEFAULT_RADII_MILES: Dict[str, Dict[str, Any]] = {
    "wildfire": {
        "default_miles": 25.0,
        "uses_radius": True,
        "min_miles": 1.0,
        "max_miles": 200.0,
        "rationale": "Search radius around a reported incident point. It cannot establish a safe distance or arrival time.",
    },
    "red_flag": {
        "default_miles": 35.0,
        "uses_radius": False,
        "min_miles": 5.0,
        "max_miles": 200.0,
        "rationale": "Active warnings matched to this point by the National Weather Service.",
    },
    "smoke_aqi": {
        "default_miles": 50.0,
        "uses_radius": False,
        "min_miles": 5.0,
        "max_miles": 250.0,
        "default_aqi_threshold": 100.0,
        "rationale": "AQI threshold evaluated at the address.",
    },
    "heat_flood": {
        "default_miles": 30.0,
        "uses_radius": False,
        "min_miles": 5.0,
        "max_miles": 200.0,
        "rationale": "Active advisories, watches and warnings matched to this point by the National Weather Service.",
    },
}

# Offline fallback lookup for common California cities/regions when Nominatim is unreachable
_CA_FALLBACK_PLACES: Dict[str, Tuple[float, float, str]] = {
    "los angeles": (34.0522, -118.2437, "Los Angeles, CA"),
    "malibu": (34.0259, -118.7798, "Malibu, CA"),
    "pacific palisades": (34.0480, -118.5260, "Pacific Palisades, Los Angeles, CA"),
    "altadena": (34.1897, -118.1312, "Altadena, CA"),
    "pasadena": (34.1478, -118.1445, "Pasadena, CA"),
    "san francisco": (37.7749, -122.4194, "San Francisco, CA"),
    "san jose": (37.3382, -121.8863, "San Jose, CA"),
    "san diego": (32.7157, -117.1611, "San Diego, CA"),
    "sacramento": (38.5816, -121.4944, "Sacramento, CA"),
    "paradise": (39.7596, -121.6219, "Paradise, Butte County, CA"),
    "chico": (39.7285, -121.8375, "Chico, CA"),
    "santa rosa": (38.4404, -122.7141, "Santa Rosa, CA"),
    "napa": (38.2975, -122.2869, "Napa, CA"),
    "santa barbara": (34.4208, -119.6982, "Santa Barbara, CA"),
    "ventura": (34.2805, -119.2945, "Ventura, CA"),
    "fresno": (36.7378, -119.7871, "Fresno, CA"),
    "redding": (40.5865, -122.3917, "Redding, CA"),
    "truckee": (39.3280, -120.1833, "Truckee / Lake Tahoe, CA"),
    "south lake tahoe": (38.9399, -119.9772, "South Lake Tahoe, CA"),
    "tahoe": (39.0968, -120.0324, "Lake Tahoe, CA"),
    "bakersfield": (35.3733, -119.0187, "Bakersfield, CA"),
    "riverside": (33.9806, -117.3755, "Riverside, CA"),
    "san bernardino": (34.1083, -117.2898, "San Bernardino, CA"),
    "palm springs": (33.8303, -116.5453, "Palm Springs, CA"),
    "monterey": (36.6002, -121.8947, "Monterey, CA"),
    "santa cruz": (36.9741, -122.0308, "Santa Cruz, CA"),
    "oakland": (37.8044, -122.2712, "Oakland, CA"),
    "berkeley": (37.8715, -122.2730, "Berkeley, CA"),
    "irvine": (33.6846, -117.8265, "Irvine, CA"),
    "anaheim": (33.8366, -117.9143, "Anaheim, CA"),
    "mountain view": (37.3861, -122.0839, "Mountain View, CA"),
}


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS-84 coordinates in statute miles."""
    r_miles = 3958.7613
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_miles * math.asin(min(1.0, math.sqrt(a)))


def geocode_california_address(address: str, timeout: float = 5.0) -> Dict[str, Any]:
    """
    Geocode any California street address, ZIP code, or city using free zero-key
    OpenStreetMap Nominatim (biased to California bounding box), with graceful
    fallback for common California cities when offline.
    """
    query = address.strip()
    if "california" not in query.lower() and ", ca" not in query.lower():
        search_q = f"{query}, California, USA"
    else:
        search_q = query

    try:
        resp = httpx.get(
            NOMINATIM_SEARCH_URL,
            params={
                "q": search_q,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "us",
                "viewbox": "-124.6,42.1,-114.0,32.4",
                "bounded": 0,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        resp.raise_for_status()
        rows = resp.json()
        if rows:
            top = rows[0]
            return {
                "latitude": round(float(top["lat"]), 5),
                "longitude": round(float(top["lon"]), 5),
                "display_name": top.get("display_name") or query,
                "source": "osm_nominatim",
            }
    except Exception as exc:
        logger.logger.warning("Nominatim geocoder unavailable, checking fallback", error=type(exc).__name__)

    low = query.lower()
    for key, (lat, lon, name) in _CA_FALLBACK_PLACES.items():
        if low.split(",")[0].strip() == key and all(part.strip() in {"ca", "california", "usa"} for part in low.split(",")[1:]):
            return {
                "latitude": lat,
                "longitude": lon,
                "display_name": name,
                "source": "california_city_fallback",
            }

    raise ValueError(
        f"Could not geocode address '{address}'. Please provide a more specific "
        "California address/city or supply explicit latitude and longitude."
    )


def _collect(futures):
    """Preserve other feeds if one provider raises outside its HTTP wrapper."""
    results = {}
    for source, job in futures.items():
        try:
            result = job.result()
            if not isinstance(result, dict) or not result.get("status"):
                raise ValueError("No provider state")
            if result["status"] == "live":
                required = {"nws": "alerts", "calfire": "incidents", "nifc": "incidents"}.get(source)
                if required and not isinstance(result.get(required), list):
                    raise ValueError("Incomplete inventory")
            results[source] = result
        except Exception as exc:
            logger.logger.warning("Monitor provider unavailable", provider=source, error=type(exc).__name__)
            results[source] = {"status": "unavailable", "source": source}
    return results


def _nearby(incidents, lat, lon, radius, now):
    """Separate recent candidate reports from old or undated WFIGS entries."""
    nearby, older = [], []
    for inc in incidents:
        if inc.get("is_active") is False or inc.get("latitude") is None or inc.get("longitude") is None:
            continue
        ilat, ilon = float(inc["latitude"]), float(inc["longitude"])
        if not (-90 <= ilat <= 90 and -180 <= ilon <= 180):
            continue
        distance = haversine_miles(lat, lon, ilat, ilon)
        if distance > radius:
            continue
        provider = inc.get("provider") or "supplied"
        when = None
        if provider == "nifc":
            try:
                when = datetime.fromtimestamp(float(inc["discovery_timestamp_ms"])/1000, timezone.utc)
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                pass
        # Recent edits can be administrative. Do not roll discovery forward.
        dated = provider != "nifc" or (when is not None and timedelta() <= now - when <= timedelta(hours=72))
        identity = inc.get("incident_id") or f"{inc['name'].casefold()}@{ilat:.4f},{ilon:.4f}"
        fire = dict(name=inc["name"], county=inc.get("county"), acres=inc.get("acres"),
                    percent_contained=inc.get("percent_contained"), distance_miles=round(distance, 1),
                    latitude=ilat, longitude=ilon, provider=provider, event_id=f"{provider}:{identity}",
                    reported_at=when.isoformat() if when else inc.get("started") or None,
                    updated_timestamp_ms=inc.get("updated_timestamp_ms"), providers=[provider])
        for previous in nearby:
            if previous["event_id"] == fire["event_id"] or (
                provider != previous["provider"] and previous["name"].casefold() == inc["name"].casefold()
                and haversine_miles(ilat, ilon, previous["latitude"], previous["longitude"]) < 1
            ):
                if provider not in previous["providers"]:
                    previous["providers"].append(provider)
                break
        else:
            (nearby if dated else older).append(fire)
    for rows in (nearby, older):
        rows.sort(key=lambda x: (x["distance_miles"], x["event_id"]))
    return nearby, older


def evaluate_enabled_monitors(*, send_notifications=False):
    """Read each statewide inventory once per sweep. Point feeds stay local to each check."""
    from ..data_ingestion.live_feeds import fetch_calfire_active_incidents, fetch_nifc_active_california_wildfires
    from ..db.database import get_session, init_db, list_monitored_addresses

    init_db()
    with get_session() as session:
        monitors = [row for row in list_monitored_addresses(session) if row["enabled"]]
    if not monitors:
        return []
    with ThreadPoolExecutor(max_workers=2) as pool:
        shared = _collect({"calfire": pool.submit(fetch_calfire_active_incidents),
                           "nifc": pool.submit(fetch_nifc_active_california_wildfires)})
    return [evaluate_monitored_address(row, incident_feeds=shared, send_notifications=send_notifications)
            for row in monitors]


def evaluate_monitored_address(
    monitor: Dict[str, Any],
    *,
    wildfires: Optional[List[Dict[str, Any]]] = None,
    send_notifications: bool = False,
    incident_feeds: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate all active wildfire, Red Flag / fire-weather, and smoke/AQI threats
    against a monitored address's configured radius and threshold preferences.
    """
    from ..data_ingestion.live_feeds import (
        PACIFIC,
        _now,
        fetch_calfire_active_incidents,
        fetch_nifc_active_california_wildfires,
        fetch_nws_california_alerts,
        fetch_open_meteo_air_quality,
        fetch_open_meteo_point_weather,
    )

    lat = float(monitor["latitude"])
    lon = float(monitor["longitude"])
    wf_radius = float(monitor["wildfire_radius_miles"])
    aqi_thresh = float(monitor["aqi_threshold"])

    # Keep each provider's validity alongside its values. An empty list is meaningful
    # only when its provider answered successfully.
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            "weather": pool.submit(fetch_open_meteo_point_weather, lat, lon),
            "air_quality": pool.submit(fetch_open_meteo_air_quality, lat, lon),
            "nws": pool.submit(fetch_nws_california_alerts, latitude=lat, longitude=lon),
        }
        if wildfires is None and incident_feeds is None:
            futures["calfire"] = pool.submit(fetch_calfire_active_incidents)
            futures["nifc"] = pool.submit(fetch_nifc_active_california_wildfires)
        data = {**(incident_feeds or {}), **_collect(futures)}

    # A malformed response may have succeeded at the HTTP layer.
    if data["weather"].get("status") == "live" and (
        (data["weather"].get("current") or {}).get("fwi") is None or not data["weather"].get("observed_at")
    ):
        data["weather"] = {**data["weather"], "status": "unavailable"}
    if data["air_quality"].get("us_aqi") is None:
        data["air_quality"] = {**data["air_quality"], "status": "unavailable"}
    feeds = {
        key: {field: result.get(field) for field in ("status", "source", "observed_at", "fetched_at", "supplemental")}
        for key, result in data.items()
    }
    if wildfires is None:
        wildfires = [
            {**incident, "provider": key} for key in ("calfire", "nifc") if feeds[key]["status"] == "live"
            for incident in data[key]["incidents"]
        ]
    nearby_fires, older_fires = _nearby(wildfires, lat, lon, wf_radius, _now())

    weather = data["weather"]
    cur = weather["current"] if weather["status"] == "live" else {}
    fwi_val = cur.get("fwi")
    aq = data["air_quality"] if feeds["air_quality"]["status"] == "live" else {}
    us_aqi = aq.get("us_aqi")
    triggered: List[Dict[str, Any]] = []
    for fire in nearby_fires:
        agency = {"nifc": "NIFC candidate", "calfire": "CAL FIRE incident"}.get(fire["provider"], "Reported fire")
        triggered.append({
            "type": "wildfire_proximity",
            "severity": "extreme" if fire["distance_miles"] <= 10.0 else "very_high",
            "event_id": fire["event_id"],
            "source": agency,
            "message": (
                f"{agency} {fire['name']} has a reported point {fire['distance_miles']} mi from {monitor['label']}. "
                "Check official incident updates. Distance to the fire edge is unknown."
            ),
        })

    if feeds["nws"]["status"] == "live":
        for alert in data["nws"].get("upcoming", []):
            if alert["event"] not in ("Fire Weather Watch", "Red Flag Warning"):
                continue
            onset = datetime.fromisoformat(alert["onset"]).astimezone(PACIFIC).strftime("%b %d, %I:%M %p %Z")
            triggered.append({
                "type": "upcoming_fire_weather", "severity": "high",
                "message": f"{alert['issuer']} issued a {alert['event']} for {monitor['label']} starting {onset}.",
                "issuer": alert["issuer"], "source": alert["issuer"],
                "event_id": alert.get("id") or f"{alert['event']}-{alert['issuer']}-{alert['onset']}",
                "onset": alert["onset"], "expires": alert["expires"], "url": alert["url"],
            })
        for alert in data["nws"]["alerts"]:
            event = alert["event"]
            if event == "Red Flag Warning":
                alert_type = "red_flag_warning"
            elif event == "Fire Weather Watch":
                alert_type = "fire_weather_watch"
            elif ("Heat" in event or "Flood" in event) and event.endswith(("Warning", "Advisory", "Watch")):
                alert_type = "heat_flood"
            else:
                continue
            expiry = datetime.fromisoformat(alert["expires"]).astimezone(PACIFIC).strftime("%b %d, %I:%M %p %Z")
            triggered.append({
                "type": alert_type,
                "severity": "extreme" if event.endswith("Warning") else "high",
                "message": f"{alert['issuer']} issued a {event} for {monitor['label']} until {expiry}.",
                "issuer": alert["issuer"],
                "source": alert["issuer"],
                "event_id": alert.get("id") or f"{event}-{alert['issuer']}-{alert['expires']}",
                "expires": alert["expires"],
                "url": alert["url"],
            })

    if fwi_val is not None:
        risk_level = (
            "extreme" if fwi_val >= 50 or cur.get("critical_fire_weather")
            else "very_high" if fwi_val >= 30
            else "high" if fwi_val >= 18
            else "moderate" if fwi_val >= 8
            else "low"
        )
        if RISK_ORDER[risk_level] >= RISK_ORDER.get(monitor.get("min_fire_risk"), RISK_ORDER["very_high"]):
            valid_at = datetime.fromisoformat(weather["observed_at"]).astimezone(PACIFIC).strftime("%b %d, %I:%M %p %Z")
            triggered.append({
                "type": "fire_danger",
                "severity": risk_level,
                "message": (
                    f"Modeled fire danger at {monitor['label']} is {risk_level.replace('_', ' ')}. "
                    f"FWI {fwi_val:.1f} from {weather['source']} at {valid_at}."
                ),
            })
    if us_aqi is not None and us_aqi >= aqi_thresh:
        triggered.append({
            "type": "smoke_aqi",
            "severity": "very_high" if us_aqi >= 150 else "high",
            "message": f"Air quality at {monitor['label']} reached US AQI {us_aqi:.0f} (threshold {aqi_thresh:g}).",
        })

    successes = sum(feed["status"] == "live" for feed in feeds.values())
    complete = successes == len(feeds) and not feeds["nws"]["supplemental"] and not older_fires
    status = "clear" if complete else "partial" if successes else "unavailable"
    deliveries: List[Dict[str, Any]] = []
    suppressed = []
    if send_notifications and triggered and "calfire" in feeds and "nifc" in feeds:
        deliveries, suppressed = notify(monitor, triggered, fwi_val, us_aqi, dispatch_homelab_alert)

    return {
        "monitor_id": monitor["id"],
        "label": monitor["label"],
        "address": monitor["address"],
        "latitude": lat,
        "longitude": lon,
        "evaluated_at": _now().isoformat(),
        "status": "alert" if triggered else status,
        "feeds": feeds,
        "coverage_complete": complete,
        "triggered_count": len(triggered),
        "triggered_alerts": triggered,
        "nearby_wildfires": nearby_fires,
        "older_candidates": older_fires,
        "nws_upcoming": data["nws"].get("upcoming", []),
        "nws_current": data["nws"].get("alerts", []),
        "weather_hours": weather.get("timeline", [])[:25] if weather["status"] == "live" else [],
        "current_weather": cur,
        "air_quality": {
            "us_aqi": us_aqi,
            "category": aq.get("category"),
            "pm2_5_ug_m3": aq.get("pm2_5_ug_m3"),
        },
        "notifications_dispatched": deliveries,
        "notifications_suppressed": suppressed,
    }
