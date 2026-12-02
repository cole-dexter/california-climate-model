"""
Live zero-API-key U.S. government meteorological, wildfire, and elevation feeds.

Data sources (all free, public, unauthenticated):
- NOAA / National Weather Service (api.weather.gov):
  - Latest METAR station observations for California airports/stations
  - Active California weather & fire alerts (Red Flag Warnings, Heat Advisories, etc.)
- NIFC WFIGS ArcGIS REST API:
  - Active California wildfire incident locations, acres burned, and containment
- USGS 3DEP Elevation Point Query Service (epqs.nationalmap.gov):
  - Real high-resolution terrain elevation with automatic analytical DEM fallback
"""

from datetime import datetime
from typing import Dict, Any, List, Optional
import httpx

from ..climate.models import AtmosphericConditions
from ..climate.geography import CaliforniaGeography
from ..utils.config import config
from ..utils.logging import ClimateModelLogger

logger = ClimateModelLogger("live_feeds")

NWS_BASE = "https://api.weather.gov"
NIFC_WFIGS_URL = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/"
    "WFIGS_Incident_Locations_Current/FeatureServer/0/query"
)
USGS_EPQS_URL = "https://epqs.nationalmap.gov/v1/json"


def _nws_headers() -> Dict[str, str]:
    return {
        "User-Agent": config.nws_user_agent,
        "Accept": "application/geo+json",
    }


def fetch_nws_station_observation(
    station_id: str,
    timeout: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Fetch the latest live METAR observation for a NOAA/NWS station (e.g., KLAX, KSFO).
    Returns normalized weather fields + AtmosphericConditions, or None if unreachable.
    """
    url = f"{NWS_BASE}/stations/{station_id.upper()}/observations/latest"
    try:
        resp = httpx.get(
            url,
            headers=_nws_headers(),
            timeout=timeout or config.live_data_timeout_seconds,
            follow_redirects=True,
        )
        resp.raise_for_status()
        data = resp.json()
        props = data.get("properties", {})
        coords = data.get("geometry", {}).get("coordinates", [None, None])

        temp_c = _val(props.get("temperature"))
        if temp_c is None:
            return None

        rh = _val(props.get("relativeHumidity"))
        if rh is None:
            rh = 50.0

        # NWS windSpeed is typically km/h (unitCode wmoUnit:km_h-1) or m/s
        wind_raw = _val(props.get("windSpeed")) or 0.0
        wind_unit = (props.get("windSpeed") or {}).get("unitCode", "")
        wind_ms = wind_raw / 3.6 if "km_h" in wind_unit else wind_raw

        wind_dir = _val(props.get("windDirection")) or 0.0
        pressure_pa = _val(props.get("barometricPressure")) or _val(props.get("seaLevelPressure")) or 101325.0
        pressure_hpa = pressure_pa / 100.0 if pressure_pa > 2000.0 else pressure_pa

        vis_m = _val(props.get("visibility"))
        visibility_km = (vis_m / 1000.0) if vis_m is not None else 16.0

        precip_m = _val(props.get("precipitationLastHour"))
        precip_mm = (precip_m * 1000.0) if precip_m is not None else 0.0

        elev_m = _val(props.get("elevation")) or 0.0
        obs_time_str = props.get("timestamp") or datetime.utcnow().isoformat()

        conditions = AtmosphericConditions(
            temperature=round(float(temp_c), 2),
            humidity=round(float(rh), 1),
            pressure=round(float(pressure_hpa), 2),
            wind_speed=round(float(wind_ms), 2),
            wind_direction=round(float(wind_dir), 1),
            precipitation=round(float(max(0.0, precip_mm)), 2),
            cloud_cover=25.0,
            visibility=round(float(max(0.1, visibility_km)), 2),
            uv_index=5.0,
        )

        return {
            "station_id": station_id.upper(),
            "observed_at": obs_time_str,
            "source": "noaa_nws",
            "latitude": coords[1],
            "longitude": coords[0],
            "elevation_m": round(float(elev_m), 1),
            "text_description": props.get("textDescription") or "",
            "conditions": conditions,
        }
    except Exception as exc:
        logger.logger.warning(
            "Failed to fetch live NWS station observation",
            station_id=station_id,
            error=str(exc),
        )
        return None


def fetch_nws_california_alerts(
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch active National Weather Service alerts for California
    (Red Flag Warnings, Heat Advisories, High Wind Warnings, Flood Watches, etc.).
    """
    url = f"{NWS_BASE}/alerts/active"
    try:
        resp = httpx.get(
            url,
            params={"area": "CA"},
            headers=_nws_headers(),
            timeout=timeout or config.live_data_timeout_seconds,
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        features = payload.get("features", [])

        alerts: List[Dict[str, Any]] = []
        red_flag_count = 0
        for feat in features:
            props = feat.get("properties", {})
            event = props.get("event", "")
            if "red flag" in event.lower():
                red_flag_count += 1
            alerts.append({
                "id": props.get("id"),
                "event": event,
                "severity": props.get("severity"),
                "certainty": props.get("certainty"),
                "urgency": props.get("urgency"),
                "headline": props.get("headline"),
                "area_desc": props.get("areaDesc"),
                "onset": props.get("onset"),
                "expires": props.get("expires"),
                "geometry": feat.get("geometry"),
            })

        return {
            "status": "live",
            "source": "NOAA National Weather Service (api.weather.gov)",
            "total_alerts": len(alerts),
            "red_flag_warnings": red_flag_count,
            "fetched_at": datetime.utcnow().isoformat(),
            "alerts": alerts,
        }
    except Exception as exc:
        logger.logger.warning("Failed to fetch live NWS alerts", error=str(exc))
        return {
            "status": "unavailable",
            "source": "NOAA National Weather Service (api.weather.gov)",
            "error": str(exc),
            "total_alerts": 0,
            "red_flag_warnings": 0,
            "fetched_at": datetime.utcnow().isoformat(),
            "alerts": [],
        }


def fetch_nifc_active_california_wildfires(
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch current active California wildfire incidents from the public NIFC
    WFIGS ArcGIS REST service (no API key required).
    """
    params = {
        "where": "POOState='US-CA' AND IncidentTypeCategory='WF'",
        "outFields": (
            "IncidentName,DailyAcres,PercentContained,FireCause,POOCounty,"
            "InitialLatitude,InitialLongitude,FireDiscoveryDateTime"
        ),
        "returnGeometry": "true",
        "f": "json",
        "resultRecordCount": 100,
    }
    try:
        resp = httpx.get(
            NIFC_WFIGS_URL,
            params=params,
            timeout=timeout or config.live_data_timeout_seconds,
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        features = payload.get("features", [])

        incidents: List[Dict[str, Any]] = []
        for feat in features:
            attrs = feat.get("attributes", {})
            geom = feat.get("geometry") or {}
            lat = attrs.get("InitialLatitude") or geom.get("y")
            lon = attrs.get("InitialLongitude") or geom.get("x")
            if lat is None or lon is None:
                continue
            incidents.append({
                "name": attrs.get("IncidentName") or "Unnamed Incident",
                "county": attrs.get("POOCounty"),
                "acres": attrs.get("DailyAcres") or 0.0,
                "percent_contained": attrs.get("PercentContained"),
                "cause": attrs.get("FireCause"),
                "latitude": round(float(lat), 5),
                "longitude": round(float(lon), 5),
                "discovery_timestamp_ms": attrs.get("FireDiscoveryDateTime"),
            })

        return {
            "status": "live",
            "source": "NIFC WFIGS Public ArcGIS Feed",
            "active_incidents": len(incidents),
            "fetched_at": datetime.utcnow().isoformat(),
            "incidents": incidents,
        }
    except Exception as exc:
        logger.logger.warning("Failed to fetch live NIFC wildfires", error=str(exc))
        return {
            "status": "unavailable",
            "source": "NIFC WFIGS Public ArcGIS Feed",
            "error": str(exc),
            "active_incidents": 0,
            "fetched_at": datetime.utcnow().isoformat(),
            "incidents": [],
        }


def fetch_usgs_elevation(
    latitude: float,
    longitude: float,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Query the free USGS 3DEP Elevation Point Query Service (EPQS) for high-resolution
    terrain elevation, falling back seamlessly to CaliforniaGeography's analytical DEM.
    """
    try:
        resp = httpx.get(
            USGS_EPQS_URL,
            params={"x": longitude, "y": latitude, "wkid": 4326, "units": "Meters"},
            timeout=timeout or min(config.live_data_timeout_seconds, 5.0),
        )
        resp.raise_for_status()
        data = resp.json()
        val = data.get("value")
        if val is not None and float(val) > -1000.0:
            elev_m = round(float(val), 2)
            return {
                "latitude": latitude,
                "longitude": longitude,
                "elevation_m": elev_m,
                "source": "usgs_3dep_live",
            }
    except Exception as exc:
        logger.logger.warning("USGS EPQS unavailable, using analytical DEM", error=str(exc))

    fallback = round(CaliforniaGeography.estimate_elevation(latitude, longitude), 2)
    return {
        "latitude": latitude,
        "longitude": longitude,
        "elevation_m": fallback,
        "source": "analytical_california_dem",
    }


def _val(measurement: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(measurement, dict):
        return None
    v = measurement.get("value")
    return float(v) if v is not None else None
