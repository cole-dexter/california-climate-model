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

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
from math import isfinite
from typing import Dict, Any, List, Optional
from zoneinfo import ZoneInfo
import httpx

from ..climate.models import AtmosphericConditions
from ..climate.geography import CaliforniaGeography
from ..utils.config import config
from . import product_cache
from .warning_map import bulletin_url, check_http_age, point_warnings
from ..utils.logging import ClimateModelLogger

logger = ClimateModelLogger("live_feeds")

NWS_BASE = "https://api.weather.gov"
NIFC_WFIGS_URL = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/"
    "WFIGS_Incident_Locations_Current/FeatureServer/0/query"
)
USGS_EPQS_URL = "https://epqs.nationalmap.gov/v1/json"
PACIFIC = ZoneInfo("America/Los_Angeles")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: str, default_zone=timezone.utc) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=default_zone)


def _current_time(value: str, default_zone=timezone.utc) -> datetime:
    """Reject stale, future or missing data instead of using retrieval time."""
    stamp = _timestamp(value, default_zone)
    if not -timedelta(minutes=15) <= _now() - stamp <= timedelta(hours=3):
        raise ValueError("Observation outside the current data window")
    return stamp


def _number(value: Any, low: float = -float("inf"), high: float = float("inf")) -> float:
    value = float(value)
    if not isfinite(value) or not low <= value <= high:
        raise ValueError("Reading outside physical bounds")
    return value


def _optional(value: Any, digits: int = 1) -> Optional[float]:
    return None if value is None or value == "" else round(_number(value), digits)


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
        rh = _val(props.get("relativeHumidity"))
        wind_raw = _val(props.get("windSpeed"))
        wind_dir = _val(props.get("windDirection"))
        pressure_pa = _val(props.get("barometricPressure")) or _val(props.get("seaLevelPressure"))
        precip_m = _val(props.get("precipitationLastHour"))
        if any(v is None for v in (temp_c, rh, wind_raw, wind_dir, pressure_pa)):
            return None
        wind_unit = props["windSpeed"].get("unitCode", "")
        wind_ms = wind_raw / 3.6 if "km_h" in wind_unit else wind_raw
        pressure_hpa = pressure_pa / 100.0 if pressure_pa > 2000.0 else pressure_pa
        vis_m = _val(props.get("visibility"))
        visibility_km = (vis_m / 1000.0) if vis_m is not None else 16.0
        precip_mm = precip_m
        if precip_m is not None and props["precipitationLastHour"].get("unitCode") == "wmoUnit:m":
            precip_mm = precip_m * 1000
        elev_m = _val(props.get("elevation"))
        obs_time_str = _current_time(props["timestamp"]).isoformat()

        conditions = AtmosphericConditions(
            temperature=round(float(temp_c), 2),
            humidity=round(float(rh), 1),
            pressure=round(float(pressure_hpa), 2),
            wind_speed=round(float(wind_ms), 2),
            wind_direction=round(float(wind_dir), 1),
            # Partial records can show temperature and wind but cannot update FWI.
            precipitation=round(max(0.0, precip_mm or 0.0), 2),
            cloud_cover=25.0,
            visibility=round(float(max(0.1, visibility_km)), 2),
            uv_index=5.0,
        )

        return {
            "station_id": station_id.upper(),
            "observed_at": obs_time_str,
            "source": "noaa_nws",
            "status": "live" if precip_mm is not None else "partial",
            "precipitation_mm_hr": _optional(precip_mm, 2),
            "latitude": coords[1],
            "longitude": coords[0],
            "elevation_m": _optional(elev_m),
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
    *,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch active National Weather Service alerts for California
    (Red Flag Warnings, Heat Advisories, High Wind Warnings, Flood Watches, etc.).
    """
    url = f"{NWS_BASE}/alerts/active"
    if (latitude is None) != (longitude is None):
        raise ValueError("Specify latitude and longitude together")
    # NWS performs the geographic match, including zone-based warnings with no polygon.
    params = {"area": "CA"} if latitude is None else {"point": f"{latitude:.4f},{longitude:.4f}"}
    try:
        resp = httpx.get(
            url,
            params=params,
            headers=_nws_headers(),
            timeout=timeout or config.live_data_timeout_seconds,
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        features = payload["features"]
        if not isinstance(features, list) or (payload.get("pagination") or {}).get("next"):
            raise ValueError("Incomplete NWS warnings")
        alerts: List[Dict[str, Any]] = []
        upcoming = []
        red_flag_count = 0
        now = _now()
        check_http_age(resp.headers, now)
        for feat in features:
            props = feat["properties"]
            event = props["event"]
            if props["status"] != "Actual" or props.get("messageType") in ("Cancel", "Error", "Ack"):
                continue
            start = _timestamp(props.get("onset") or props["effective"])
            end = _timestamp(props["expires"])
            if props.get("ends"):
                end = min(end, _timestamp(props["ends"]))
            issued = _timestamp(props.get("effective") or props.get("sent") or start.isoformat())
            if not issued <= now < end:
                continue
            if event == "Red Flag Warning" and start <= now:
                red_flag_count += 1
            (alerts if start <= now else upcoming).append({
                "id": props.get("id"),
                "event": event,
                "issuer": props.get("senderName") or "National Weather Service",
                "url": bulletin_url(props["id"]) if props.get("id") else url,
                "issued_at": issued.isoformat(),
                "severity": props.get("severity"),
                "certainty": props.get("certainty"),
                "urgency": props.get("urgency"),
                "headline": props.get("headline"),
                "area_desc": props.get("areaDesc"),
                "onset": start.isoformat(),
                "expires": end.isoformat(),
                "geometry": feat.get("geometry"),
            })

        return {
            "status": "live",
            "source": "NOAA National Weather Service (api.weather.gov)",
            "total_alerts": len(alerts),
            "red_flag_warnings": red_flag_count,
            "fetched_at": _now().isoformat(),
            "alerts": alerts,
            "upcoming": upcoming,
        }
    except Exception as exc:
        logger.logger.warning("Failed to fetch live NWS alerts", error=type(exc).__name__)
        if latitude is not None:
            try:
                return point_warnings(latitude, longitude, timeout or config.live_data_timeout_seconds, _now())
            except Exception as backup_error:
                logger.logger.warning("NOAA warning map unavailable", error=type(backup_error).__name__)
        return {
            "status": "unavailable",
            "source": "NOAA National Weather Service (api.weather.gov)",
            "error": str(exc),
            "total_alerts": None,
            "red_flag_warnings": None,
            "fetched_at": _now().isoformat(),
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
        "where": ("POOState='US-CA' AND IncidentTypeCategory='WF' AND ActiveFireCandidate=1 "
                  "AND IsValid=1 AND IsQuarantined=0 AND FireOutDateTime IS NULL"),
        "outFields": (
            "IncidentName,IncidentSize,PercentContained,FireCause,POOCounty,"
            "InitialLatitude,InitialLongitude,FireDiscoveryDateTime,IrwinID,ModifiedOnDateTime_dt"
        ),
        "returnGeometry": "true",
        "f": "json",
        "outSR": 4326,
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
        if payload.get("error") or payload.get("exceededTransferLimit"):
            raise ValueError("NIFC returned an error or an incomplete result")
        if not isinstance(payload.get("features"), list):
            raise ValueError("Missing incident list")
        check_http_age(resp.headers, _now())
        features = payload["features"]
        incidents: List[Dict[str, Any]] = []
        for feat in features:
            attrs = feat.get("attributes", {})
            geom = feat.get("geometry") or {}
            lat = attrs.get("InitialLatitude") or geom.get("y")
            lon = attrs.get("InitialLongitude") or geom.get("x")
            if lat is None or lon is None:
                raise ValueError("Missing NIFC incident coordinates")
            incidents.append({
                "name": attrs.get("IncidentName") or "Unnamed Incident",
                "incident_id": attrs.get("IrwinID"),
                "updated_timestamp_ms": attrs.get("ModifiedOnDateTime_dt"),
                "provider": "nifc",
                "county": attrs.get("POOCounty"),
                "acres": _optional(attrs.get("IncidentSize")),
                "percent_contained": attrs.get("PercentContained"),
                "cause": attrs.get("FireCause"),
                "latitude": round(_number(lat, 31.0, 43.0), 5),
                "longitude": round(_number(lon, -126.0, -113.0), 5),
                "discovery_timestamp_ms": attrs.get("FireDiscoveryDateTime"),
            })

        return {
            "status": "live",
            "source": "NIFC WFIGS Public ArcGIS Feed",
            "active_incidents": len(incidents),
            "fetched_at": _now().isoformat(),
            "incidents": incidents,
        }
    except Exception as exc:
        logger.logger.warning("Failed to fetch live NIFC wildfires", error=str(exc))
        return {
            "status": "unavailable",
            "source": "NIFC WFIGS Public ArcGIS Feed",
            "error": str(exc),
            "active_incidents": None,
            "fetched_at": _now().isoformat(),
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
        logger.logger.warning("USGS EPQS unavailable, using analytical DEM", error=type(exc).__name__)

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
    return _number(v) if v is not None else None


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


def _weather_product(
    latitude: float,
    longitude: float,
    hours: List[tuple[datetime, AtmosphericConditions]],
    current_index: int,
    *,
    live: bool,
) -> Dict[str, Any]:
    """Use the same hourly series for current, rolling 24-hour and daily estimates."""
    from ..fire_risk.fire_indices import evaluate_fire_weather_indices

    stamp, current = hours[current_index]
    by_day: Dict[date, List[AtmosphericConditions]] = {}
    for timestamp, conditions in hours:
        by_day.setdefault(timestamp.date(), []).append(conditions)

    # Spin up the moisture codes over ten complete local days. Do not use today's
    # forecast rain in the current estimate or advance the daily codes every hour.
    previous = None
    dry_days = 0
    outlook = []
    for offset in range(-10, 7):
        day = stamp.date() + timedelta(days=offset)
        records = by_day[day]
        if len(records) not in (23, 24, 25):  # Pacific daylight-saving transitions
            raise ValueError("Incomplete forecast day")
        rain = sum(c.precipitation for c in records)
        peak = max(c.temperature for c in records)
        rh = min(c.humidity for c in records)
        wind = max(c.wind_speed for c in records)
        daily = AtmosphericConditions(
            temperature=peak, humidity=rh, wind_speed=wind, precipitation=rain / 24,
            pressure=records[0].pressure, wind_direction=records[0].wind_direction,
            cloud_cover=records[0].cloud_cover, visibility=records[0].visibility, uv_index=records[0].uv_index,
        )
        dry_days = 0 if rain >= 0.5 else dry_days + 1
        previous = evaluate_fire_weather_indices(
            daily, month=day.month, days_since_rain=dry_days, previous=previous, rain_24h_mm=rain,
        )
        if offset >= 0:
            outlook.append({
                "date": day.isoformat(),
                "temp_max_c": round(peak, 1),
                "rh_min_pct": round(rh, 1),
                "wind_max_ms": round(wind, 1),
                "precip_mm": round(rain, 1),
                "fwi": round(previous.fwi, 1),
                "ffwi": round(previous.fosberg_ffwi, 1),
                "ffmc": previous.ffmc,
                "dmc": previous.dmc,
                "dc": previous.dc,
                "days_since_rain": dry_days,
                "critical_fire_weather": previous.red_flag_warning,
            })

    # Advance each estimate from the corresponding hour 24 elapsed hours earlier.
    # Summing separate windows avoids counting yesterday's rain twice.
    hourly_indices = []
    last_rain = 0
    timeline = []
    for i in range(current_index + (25 if live else 1)):
        dt, cond = hours[i]
        if cond.precipitation >= 0.2:
            last_rain = i
        dry_days = (i - last_rain) // 24
        rain = sum(c.precipitation for _, c in hours[max(0, i - 23):i + 1])
        idx = evaluate_fire_weather_indices(
            cond, month=dt.month, days_since_rain=dry_days,
            previous=hourly_indices[i - 24] if i >= 24 else None, rain_24h_mm=rain,
        )
        hourly_indices.append(idx)
        if i < current_index:
            continue
        timeline.append({
            "hour": i - current_index,
            "timestamp": dt.isoformat(),
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "pressure_hpa": cond.pressure,
            "wind_speed_ms": cond.wind_speed,
            "wind_direction_deg": cond.wind_direction,
            "precipitation_mm_hr": cond.precipitation,
            "rain_24h_mm": round(rain, 2),
            "days_since_rain": dry_days,
            "ffmc": idx.ffmc,
            "dmc": idx.dmc,
            "dc": idx.dc,
            "weather_condition": cond.weather_condition.value,
            "cloud_cover_pct": cond.cloud_cover,
            "vpd_kpa": idx.vpd_kpa,
            "fwi": idx.fwi,
            "fosberg_ffwi": idx.fosberg_ffwi,
            "critical_fire_weather": idx.red_flag_warning,
        })
    point = timeline[0]
    return {
        "status": "live" if live else "fallback",
        "source": "Open-Meteo hourly forecast" if live else "CaliforniaWeatherEngine (offline simulation)",
        "latitude": latitude,
        "longitude": longitude,
        "fetched_at": _now().isoformat(),
        "observed_at": stamp.isoformat() if live else None,
        "current": {
            "timestamp": stamp.isoformat(),
            "hour": stamp.hour,
            "temperature": current.temperature,
            "humidity": current.humidity,
            "pressure": current.pressure,
            "wind_speed": current.wind_speed,
            "wind_direction": current.wind_direction,
            "precipitation": current.precipitation,
            "cloud_cover": current.cloud_cover,
            "vpd_kpa": point["vpd_kpa"],
            "fwi": point["fwi"],
            "fosberg_ffwi": point["fosberg_ffwi"],
            "critical_fire_weather": point["critical_fire_weather"],
            "days_since_rain": point["days_since_rain"],
            "ffmc": point["ffmc"],
            "dmc": point["dmc"],
            "dc": point["dc"],
        },
        "timeline": timeline if live else [],
        "outlook_7d": outlook,
    }


@lru_cache(maxsize=64)
def _live_weather(latitude: float, longitude: float, timeout: float, minute: int) -> Dict[str, Any]:
    """Share successful products for this minute only, retaining the actual retrieval timestamp."""
    key = ("point-weather", latitude, longitude, minute)
    saved = product_cache.read(key)
    if saved:
        try:
            report = json.loads(saved)
            if (report["status"] == "live" and report["latitude"] == latitude and report["longitude"] == longitude
                    and int(datetime.fromisoformat(report["fetched_at"]).timestamp() // 60) == minute):
                return report
        except (KeyError, TypeError, ValueError):
            pass
    report = _provider_weather(latitude, longitude, timeout)
    if report["status"] == "live":
        product_cache.write(key, json.dumps(report).encode(), 60)
    return report


def _provider_weather(latitude: float, longitude: float, timeout: float) -> Dict[str, Any]:
    response = httpx.get(
        OPEN_METEO_FORECAST_URL,
        params={
            "latitude": round(latitude, 4),
            "longitude": round(longitude, 4),
            "hourly": (
                "temperature_2m,relative_humidity_2m,surface_pressure,wind_speed_10m,"
                "wind_direction_10m,precipitation,cloud_cover,uv_index"
            ),
            "wind_speed_unit": "ms",
            "past_days": 11,
            "forecast_days": 8,
            # UTC input preserves both occurrences of 01:00 when daylight saving ends.
            "timezone": "GMT",
        },
        timeout=timeout,
        follow_redirects=True,
    )
    response.raise_for_status()
    payload = response.json()
    hourly = payload["hourly"]
    current = _now().replace(minute=0, second=0, microsecond=0)
    stamps = [_timestamp(s) for s in hourly["time"]]
    current_index = first_forecast = stamps.index(current)
    today = current.astimezone(PACIFIC).date()
    if any(b - a != timedelta(hours=1) for a, b in zip(stamps, stamps[1:])):
        raise ValueError("Nonconsecutive hourly forecast times")
    hours = []
    for n, stamp in enumerate(stamps):
        day_offset = (stamp.astimezone(PACIFIC).date() - today).days
        if day_offset < -10:
            current_index -= 1
            continue
        if day_offset > 6:
            continue
        cond = AtmosphericConditions(
            temperature=_number(hourly["temperature_2m"][n], -100, 70),
            humidity=_number(hourly["relative_humidity_2m"][n], 0, 100),
            pressure=_number(hourly["surface_pressure"][n], 300, 1200),
            wind_speed=_number(hourly["wind_speed_10m"][n], 0, 150),
            wind_direction=_number(hourly["wind_direction_10m"][n], 0, 360),
            precipitation=_number(hourly["precipitation"][n], 0, 500),
            cloud_cover=_number(hourly["cloud_cover"][n], 0, 100),
            visibility=18.0, uv_index=6.0,  # unused by the fire indices
        )
        hours.append((stamp.astimezone(PACIFIC), cond))
    report = _weather_product(latitude, longitude, hours, current_index, live=True)
    report["location"] = {"latitude": latitude, "longitude": longitude}
    elevation = _optional(payload.get("elevation"))
    if elevation is not None:
        report["location"]["elevation_m"] = elevation
    # Preserve missing UV as null. The ellipse can use real solar drying when
    # provided, including zero at night, without exposing a placeholder reading.
    uv = hourly.get("uv_index") or []
    for i, frame in enumerate(report["timeline"], start=first_forecast):
        frame["uv_index"] = _optional(uv[i], 2) if i < len(uv) else None
    return report


def fetch_open_meteo_point_weather(
    latitude: float,
    longitude: float,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """Get point weather, with a separate, explicitly marked simulation when offline."""
    from ..climate.models import GeographicPoint
    from ..climate.weather_engine import WeatherSimulationEngine, forecast_hour

    try:
        return _live_weather(
            latitude, longitude, timeout or min(config.live_data_timeout_seconds, 6.0), int(_now().timestamp() // 60),
        )
    except Exception as exc:
        logger.logger.warning("Open-Meteo unavailable, using offline simulation", error=type(exc).__name__)
        stamp = _now().astimezone(PACIFIC).replace(minute=0, second=0, microsecond=0)
        midnight = stamp.replace(hour=0, fold=0)
        start = midnight - timedelta(days=10)
        end = midnight + timedelta(days=7)
        # Complete local calendar days can contain 23 or 25 elapsed hours.
        duration = int((end.timestamp() - start.timestamp()) // 3600)
        current_index = int((stamp.timestamp() - start.timestamp()) // 3600)
        point = GeographicPoint(latitude, longitude, CaliforniaGeography.estimate_elevation(latitude, longitude))
        model = WeatherSimulationEngine(seed=42)
        forecast = model.generate_weather_forecast(point, start, duration_hours=duration - 1)
        hours = [(forecast_hour(start, i), c) for i, c in enumerate(forecast.conditions)]
        return _weather_product(latitude, longitude, hours, current_index, live=False)


def fetch_open_meteo_air_quality(
    latitude: float,
    longitude: float,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch free, zero-key real-time PM2.5, PM10, US AQI, and wildfire smoke/dust
    aerosols from Open-Meteo. Missing data is unavailable, never estimated.
    """
    params = {
        "latitude": round(latitude, 4),
        "longitude": round(longitude, 4),
        "current": "us_aqi,pm2_5,pm10,dust,aerosol_optical_depth",
        "timezone": "GMT",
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
        stamp = _current_time(cur["time"]).astimezone(PACIFIC)
        aqi = _number(cur["us_aqi"])
        if aqi < 0:
            raise ValueError("Negative AQI")
        return {
            "status": "live",
            "source": "Open-Meteo Air Quality",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": _now().isoformat(),
            "observed_at": stamp.isoformat(),
            "us_aqi": round(aqi, 1),
            "category": _aqi_category(aqi),
            "pm2_5_ug_m3": _optional(cur.get("pm2_5")),
            "pm10_ug_m3": _optional(cur.get("pm10")),
            "dust_ug_m3": _optional(cur.get("dust")),
            "aerosol_optical_depth": _optional(cur.get("aerosol_optical_depth"), 3),
        }
    except Exception as exc:
        logger.logger.warning("Open-Meteo Air Quality unavailable", error=type(exc).__name__)
        return {
            "status": "unavailable",
            "source": "Open-Meteo Air Quality",
            "latitude": latitude,
            "longitude": longitude,
            "fetched_at": _now().isoformat(),
            "observed_at": None,
            "us_aqi": None,
            "category": None,
            "pm2_5_ug_m3": None,
            "pm10_ug_m3": None,
            "dust_ug_m3": None,
            "aerosol_optical_depth": None,
        }


def fetch_calfire_active_incidents(
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch live California active wildfire incidents from the public CAL FIRE
    GeoJSON API (zero API key required), with graceful offline fallback.
    """
    try:
        resp = httpx.get(
            CALFIRE_INCIDENTS_URL,
            params={"inactive": "false"},
            timeout=timeout or min(config.live_data_timeout_seconds, 6.0),
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
        features = payload["features"]
        check_http_age(resp.headers, _now())
        if not isinstance(features, list):
            raise ValueError("Missing CAL FIRE incident list")
        incidents: List[Dict[str, Any]] = []
        for feat in features:
            props = feat.get("properties") or {}
            if str(props.get("IsActive", True)).lower() in ("false", "0"):
                continue
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates") or []
            if len(coords) < 2:
                raise ValueError("Missing CAL FIRE incident coordinates")
            lon, lat = float(coords[0]), float(coords[1])
            if not (32.0 <= lat <= 42.5 and -125.0 <= lon <= -113.5):
                continue
            incidents.append({
                "name": props.get("Name") or "Unnamed CAL FIRE Incident",
                "incident_id": props.get("UniqueId") or props.get("UniqueID") or props.get("Id"),
                "provider": "calfire",
                "county": props.get("County") or "California",
                "acres": _optional(props.get("AcresBurned")),
                "percent_contained": _optional(props.get("PercentContained")),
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
            "fetched_at": _now().isoformat(),
            "incidents": incidents,
        }
    except Exception as exc:
        logger.logger.warning("CAL FIRE feed unavailable", error=str(exc))
        return {
            "status": "unavailable",
            "source": "CAL FIRE Public Incident GeoJSON",
            "error": str(exc),
            "active_incidents": None,
            "fetched_at": _now().isoformat(),
            "incidents": [],
        }
