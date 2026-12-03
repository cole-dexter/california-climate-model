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


OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
CALFIRE_INCIDENTS_URL = "https://incidents.fire.ca.gov/umbraco/api/IncidentApi/GeoJsonList"


def _aqi_category(aqi: float) -> str:
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for Sensitive"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very Unhealthy"
    return "Hazardous"


def fetch_open_meteo_point_weather(
    latitude: float,
    longitude: float,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch free, zero-key real-time weather (HRRR/GFS blend) and 7-day daily
    fire-weather outlook for any California coordinate from Open-Meteo,
    falling back to CaliforniaWeatherSimulationEngine when offline.
    """
    from ..climate.models import GeographicPoint
    from ..climate.weather_engine import WeatherSimulationEngine
    from ..fire_risk.fire_indices import evaluate_fire_weather_indices

    now = datetime.utcnow()
    params = {
        "latitude": round(latitude, 4),
        "longitude": round(longitude, 4),
        "current": (
            "temperature_2m,relative_humidity_2m,surface_pressure,"
            "wind_speed_10m,wind_direction_10m,precipitation,cloud_cover"
        ),
        "daily": (
            "temperature_2m_max,relative_humidity_2m_min,"
            "wind_speed_10m_max,precipitation_sum"
        ),
        "wind_speed_unit": "ms",
        "forecast_days": 7,
        "timezone": "America/Los_Angeles",
    }

    try:
        resp = httpx.get(
            OPEN_METEO_FORECAST_URL,
            params=params,
            timeout=timeout or min(config.live_data_timeout_seconds, 6.0),
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        cur = payload.get("current") or {}
        daily = payload.get("daily") or {}

        temp = float(cur.get("temperature_2m", 22.0))
        rh = max(4.0, min(100.0, float(cur.get("relative_humidity_2m", 45.0))))
        pres = float(cur.get("surface_pressure", 1013.25))
        ws = float(cur.get("wind_speed_10m", 4.0))
        wd = float(cur.get("wind_direction_10m", 270.0))
        precip = float(cur.get("precipitation", 0.0))
        cloud = float(cur.get("cloud_cover", 15.0))

        cond = AtmosphericConditions(
            temperature=round(temp, 2),
            humidity=round(rh, 1),
            pressure=round(pres, 2),
            wind_speed=round(ws, 2),
            wind_direction=round(wd, 1),
            precipitation=round(precip, 2),
            cloud_cover=round(cloud, 1),
            visibility=18.0,
            uv_index=6.0,
        )
        cur_fwi = evaluate_fire_weather_indices(cond, month=now.month, days_since_rain=18)

        dates = daily.get("time") or []
        t_maxs = daily.get("temperature_2m_max") or []
        rh_mins = daily.get("relative_humidity_2m_min") or []
        w_maxs = daily.get("wind_speed_10m_max") or []
        p_sums = daily.get("precipitation_sum") or []

        outlook: List[Dict[str, Any]] = []
        for i, d_str in enumerate(dates[:7]):
            dt = float(t_maxs[i]) if i < len(t_maxs) and t_maxs[i] is not None else temp
            drh = float(rh_mins[i]) if i < len(rh_mins) and rh_mins[i] is not None else rh
            dw = float(w_maxs[i]) if i < len(w_maxs) and w_maxs[i] is not None else ws
            dp = float(p_sums[i]) if i < len(p_sums) and p_sums[i] is not None else 0.0
            d_cond = AtmosphericConditions(
                temperature=dt, humidity=max(5.0, drh), pressure=pres,
                wind_speed=dw, wind_direction=wd, precipitation=dp / 24.0,
                cloud_cover=cloud, visibility=18.0, uv_index=6.0,
            )
            idx = evaluate_fire_weather_indices(d_cond, month=now.month, days_since_rain=18 + i)
            outlook.append({
                "date": d_str,
                "temp_max_c": round(dt, 1),
                "rh_min_pct": round(drh, 1),
                "wind_max_ms": round(dw, 1),
                "precip_mm": round(dp, 1),
                "fwi": round(idx.fwi, 1),
                "ffwi": round(idx.fosberg_ffwi, 1),
                "red_flag": idx.red_flag_warning,
            })

        return {
            "status": "live",
            "source": "Open-Meteo HRRR/GFS (zero-key)",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": now.isoformat(),
            "current": {
                "temperature": cond.temperature,
                "humidity": cond.humidity,
                "pressure": cond.pressure,
                "wind_speed": cond.wind_speed,
                "wind_direction": cond.wind_direction,
                "precipitation": cond.precipitation,
                "cloud_cover": cond.cloud_cover,
                "vpd_kpa": round(cond.vpd_kpa, 3),
                "fwi": cur_fwi.fwi,
                "fosberg_ffwi": cur_fwi.fosberg_ffwi,
                "red_flag_warning": cur_fwi.red_flag_warning,
            },
            "outlook_7d": outlook,
        }
    except Exception as exc:
        logger.logger.warning("Open-Meteo unavailable, using local physics fallback", error=str(exc))
        engine = WeatherSimulationEngine()
        pt = GeographicPoint(latitude, longitude, CaliforniaGeography.estimate_elevation(latitude, longitude))
        cond = engine.generate_atmospheric_conditions(pt, now, scenario="baseline")
        cur_fwi = evaluate_fire_weather_indices(cond, month=now.month, days_since_rain=18)
        outlook = []
        for i in range(7):
            d_dt = now.replace(hour=14, minute=0, second=0, microsecond=0)
            c_i = engine.generate_atmospheric_conditions(pt, d_dt, scenario="baseline")
            idx = evaluate_fire_weather_indices(c_i, month=now.month, days_since_rain=18 + i)
            outlook.append({
                "date": f"Day +{i + 1}",
                "temp_max_c": round(c_i.temperature, 1),
                "rh_min_pct": round(c_i.humidity, 1),
                "wind_max_ms": round(c_i.wind_speed, 1),
                "precip_mm": round(c_i.precipitation * 24.0, 1),
                "fwi": round(idx.fwi, 1),
                "ffwi": round(idx.fosberg_ffwi, 1),
                "red_flag": idx.red_flag_warning,
            })
        return {
            "status": "fallback",
            "source": "CaliforniaWeatherEngine (offline fallback)",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": now.isoformat(),
            "current": {
                "temperature": round(cond.temperature, 2),
                "humidity": round(cond.humidity, 1),
                "pressure": round(cond.pressure, 2),
                "wind_speed": round(cond.wind_speed, 2),
                "wind_direction": round(cond.wind_direction, 1),
                "precipitation": round(cond.precipitation, 2),
                "cloud_cover": round(cond.cloud_cover, 1),
                "vpd_kpa": round(cond.vpd_kpa, 3),
                "fwi": cur_fwi.fwi,
                "fosberg_ffwi": cur_fwi.fosberg_ffwi,
                "red_flag_warning": cur_fwi.red_flag_warning,
            },
            "outlook_7d": outlook,
        }


def fetch_open_meteo_air_quality(
    latitude: float,
    longitude: float,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch free, zero-key real-time PM2.5, PM10, US AQI, and wildfire smoke/dust
    aerosols from Open-Meteo Air Quality API, with graceful offline fallback.
    """
    now = datetime.utcnow()
    params = {
        "latitude": round(latitude, 4),
        "longitude": round(longitude, 4),
        "current": "us_aqi,pm2_5,pm10,dust,aerosol_optical_depth",
        "timezone": "America/Los_Angeles",
    }
    try:
        resp = httpx.get(
            OPEN_METEO_AIR_QUALITY_URL,
            params=params,
            timeout=timeout or min(config.live_data_timeout_seconds, 5.0),
            follow_redirects=True,
        )
        resp.raise_for_status()
        cur = resp.json().get("current") or {}
        aqi = float(cur.get("us_aqi") or 32.0)
        pm25 = float(cur.get("pm2_5") or 7.5)
        pm10 = float(cur.get("pm10") or 14.0)
        dust = float(cur.get("dust") or 2.0)
        aod = float(cur.get("aerosol_optical_depth") or 0.12)
        return {
            "status": "live",
            "source": "Open-Meteo Air Quality (zero-key)",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": now.isoformat(),
            "us_aqi": round(aqi, 1),
            "category": _aqi_category(aqi),
            "pm2_5_ug_m3": round(pm25, 1),
            "pm10_ug_m3": round(pm10, 1),
            "dust_ug_m3": round(dust, 1),
            "aerosol_optical_depth": round(aod, 3),
        }
    except Exception as exc:
        logger.logger.warning("Open-Meteo Air Quality unavailable", error=str(exc))
        return {
            "status": "fallback",
            "source": "Baseline California Air Quality Estimate",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": now.isoformat(),
            "us_aqi": 38.0,
            "category": "Good",
            "pm2_5_ug_m3": 9.1,
            "pm10_ug_m3": 16.4,
            "dust_ug_m3": 3.2,
            "aerosol_optical_depth": 0.14,
        }


def fetch_calfire_active_incidents(
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch live California active wildfire incidents from the public CAL FIRE
    GeoJSON API (zero API key required), with graceful offline fallback.
    """
    now = datetime.utcnow()
    try:
        resp = httpx.get(
            CALFIRE_INCIDENTS_URL,
            params={"inactive": "false"},
            timeout=timeout or min(config.live_data_timeout_seconds, 6.0),
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        features = payload.get("features") or []
        incidents: List[Dict[str, Any]] = []
        for feat in features:
            props = feat.get("properties") or {}
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates") or []
            if len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            if not (32.0 <= lat <= 42.5 and -125.0 <= lon <= -113.5):
                continue
            incidents.append({
                "name": props.get("Name") or "Unnamed CAL FIRE Incident",
                "county": props.get("County") or "California",
                "acres": float(props.get("AcresBurned") or 0.0),
                "percent_contained": float(props.get("PercentContained") or 0.0),
                "started": props.get("Started") or "",
                "is_active": bool(props.get("IsActive", True)),
                "latitude": round(lat, 5),
                "longitude": round(lon, 5),
                "url": props.get("Url") or "",
            })
        return {
            "status": "live",
            "source": "CAL FIRE Public Incident GeoJSON",
            "active_incidents": len(incidents),
            "fetched_at": now.isoformat(),
            "incidents": incidents,
        }
    except Exception as exc:
        logger.logger.warning("CAL FIRE feed unavailable", error=str(exc))
        return {
            "status": "unavailable",
            "source": "CAL FIRE Public Incident GeoJSON",
            "error": str(exc),
            "active_incidents": 0,
            "fetched_at": now.isoformat(),
            "incidents": [],
        }
