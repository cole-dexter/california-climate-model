"""
Address geocoding (free zero-key OpenStreetMap Nominatim with offline fallback),
great-circle proximity math, incident-specific default alert radii, and
live threat evaluation for monitored California addresses.
"""

import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import httpx

from .alerts import dispatch_homelab_alert, should_trigger_alert
from .logging import ClimateModelLogger

logger = ClimateModelLogger("address_monitor")

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "california-climate-model/2.2 (https://github.com/cole-dexter/california-climate-model)"

# Incident-specific recommended default monitoring radii (miles)
INCIDENT_DEFAULT_RADII_MILES: Dict[str, Dict[str, Any]] = {
    "wildfire": {
        "default_miles": 25.0,
        "min_miles": 1.0,
        "max_miles": 200.0,
        "rationale": (
            "Wind-driven California wildfires (Santa Ana / Diablo) can travel 10-15 miles "
            "in 2-4 hours; 25 miles gives early evacuation prep without distant noise."
        ),
    },
    "red_flag": {
        "default_miles": 35.0,
        "min_miles": 5.0,
        "max_miles": 200.0,
        "rationale": (
            "NWS Red Flag Warnings and offshore wind events act at basin/county scale; "
            "35 miles captures local and adjacent ridge fire-weather hazards."
        ),
    },
    "smoke_aqi": {
        "default_miles": 50.0,
        "min_miles": 5.0,
        "max_miles": 250.0,
        "default_aqi_threshold": 100.0,
        "rationale": (
            "Wildfire smoke plumes routinely degrade PM2.5/US AQI 50+ miles downwind; "
            "default US AQI >= 100 alerts when air becomes Unhealthy for Sensitive Groups."
        ),
    },
    "heat_flood": {
        "default_miles": 30.0,
        "min_miles": 5.0,
        "max_miles": 200.0,
        "rationale": (
            "Atmospheric rivers, flash floods, and heat domes span mesoscale corridors "
            "of ~30 miles around a residence."
        ),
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
        logger.logger.warning("Nominatim geocoder unavailable, checking fallback", error=str(exc))

    low = query.lower()
    for key, (lat, lon, name) in _CA_FALLBACK_PLACES.items():
        if key in low:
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


def evaluate_monitored_address(
    monitor: Dict[str, Any],
    *,
    wildfires: Optional[List[Dict[str, Any]]] = None,
    send_notifications: bool = False,
) -> Dict[str, Any]:
    """
    Evaluate all active wildfire, Red Flag / fire-weather, and smoke/AQI threats
    against a monitored address's configured radius and threshold preferences.
    """
    from ..data_ingestion.live_feeds import (
        fetch_calfire_active_incidents,
        fetch_nifc_active_california_wildfires,
        fetch_open_meteo_air_quality,
        fetch_open_meteo_point_weather,
    )

    lat = float(monitor["latitude"])
    lon = float(monitor["longitude"])
    wf_radius = float(monitor["wildfire_radius_miles"])
    aqi_thresh = float(monitor["aqi_threshold"])

    # 1. Gather active wildfires (CAL FIRE + NIFC merged) if not pre-supplied
    if wildfires is None:
        cf = fetch_calfire_active_incidents()
        nifc = fetch_nifc_active_california_wildfires()
        seen_names = set()
        merged: List[Dict[str, Any]] = []
        for inc in (cf.get("incidents") or []) + (nifc.get("incidents") or []):
            key = str(inc.get("name", "")).strip().lower()
            if key and key not in seen_names:
                seen_names.add(key)
                merged.append(inc)
        wildfires = merged

    nearby_fires: List[Dict[str, Any]] = []
    for inc in wildfires:
        ilat, ilon = inc.get("latitude"), inc.get("longitude")
        if ilat is None or ilon is None:
            continue
        dist_mi = haversine_miles(lat, lon, float(ilat), float(ilon))
        if dist_mi <= wf_radius:
            nearby_fires.append({
                "name": inc.get("name", "Wildfire"),
                "county": inc.get("county", "California"),
                "acres": inc.get("acres", 0.0),
                "percent_contained": inc.get("percent_contained"),
                "distance_miles": round(dist_mi, 1),
                "latitude": ilat,
                "longitude": ilon,
            })
    nearby_fires.sort(key=lambda x: x["distance_miles"])

    # 2. Live point weather + FWI + Red Flag Warning
    weather = fetch_open_meteo_point_weather(lat, lon)
    cur = weather.get("current") or {}
    fwi_val = float(cur.get("fwi") or 0.0)
    red_flag = bool(cur.get("red_flag_warning", False))
    risk_level = (
        "extreme" if fwi_val >= 50 or red_flag
        else "very_high" if fwi_val >= 30
        else "high" if fwi_val >= 18
        else "moderate" if fwi_val >= 8
        else "low"
    )

    # 3. Live Smoke / Air Quality
    aq = fetch_open_meteo_air_quality(lat, lon)
    us_aqi = float(aq.get("us_aqi") or 0.0)
    smoke_alert = us_aqi >= aqi_thresh

    # Assemble triggered alerts
    triggered: List[Dict[str, Any]] = []
    if nearby_fires:
        closest = nearby_fires[0]
        triggered.append({
            "type": "wildfire_proximity",
            "severity": "extreme" if closest["distance_miles"] <= 10.0 else "very_high",
            "message": (
                f"{len(nearby_fires)} active wildfire(s) within {wf_radius:.0f} mi of "
                f"{monitor['label']}: closest is {closest['name']} ({closest['distance_miles']} mi away, "
                f"{closest['acres']:,.0f} ac)."
            ),
        })
    if should_trigger_alert(risk_level, red_flag):
        triggered.append({
            "type": "red_flag_warning" if red_flag else "fire_danger",
            "severity": "extreme" if red_flag else risk_level,
            "message": (
                f"{'RED FLAG WARNING' if red_flag else 'Elevated Fire Danger'} at {monitor['label']}: "
                f"FWI {fwi_val:.1f}, Temp {cur.get('temperature')}°C, RH {cur.get('humidity')}%, "
                f"Wind {cur.get('wind_speed')} m/s."
            ),
        })
    if smoke_alert:
        triggered.append({
            "type": "smoke_aqi",
            "severity": "very_high" if us_aqi >= 150 else "high",
            "message": (
                f"Wildfire Smoke / Air Quality Alert at {monitor['label']}: "
                f"US AQI {us_aqi:.0f} ({aq.get('category')}), PM2.5 {aq.get('pm2_5_ug_m3')} µg/m³ "
                f"(threshold {aqi_thresh:.0f})."
            ),
        })

    deliveries: List[Dict[str, Any]] = []
    if send_notifications and triggered:
        for alert in triggered:
            res = dispatch_homelab_alert(
                title=f"[{monitor['label']}] {alert['type'].replace('_', ' ').title()}",
                message=alert["message"],
                severity=alert["severity"],
                metadata={
                    "Address": monitor["address"],
                    "Wildfire Radius": f"{wf_radius} mi",
                    "FWI": fwi_val,
                    "US AQI": us_aqi,
                },
            )
            deliveries.extend(res)

    return {
        "monitor_id": monitor["id"],
        "label": monitor["label"],
        "address": monitor["address"],
        "latitude": lat,
        "longitude": lon,
        "evaluated_at": datetime.utcnow().isoformat(),
        "status": "alert" if triggered else "clear",
        "triggered_count": len(triggered),
        "triggered_alerts": triggered,
        "nearby_wildfires": nearby_fires,
        "current_weather": cur,
        "air_quality": {
            "us_aqi": us_aqi,
            "category": aq.get("category"),
            "pm2_5_ug_m3": aq.get("pm2_5_ug_m3"),
        },
        "notifications_dispatched": deliveries,
    }
