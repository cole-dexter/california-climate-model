"""Batched Open-Meteo forecasts for the live statewide map."""

import json
import logging
import math
import threading
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Optional

import httpx

from ..climate.geography import CaliforniaGeography
from ..climate.models import AtmosphericConditions, GeographicPoint
from ..climate.observatory import PACIFIC, weather_values
from ..climate.weather_engine import WeatherSimulationEngine
from ..utils.config import config
from .live_feeds import OPEN_METEO_FORECAST_URL
from . import product_cache

_LOG = logging.getLogger(__name__)
# 72 locations per hourly request, independent of the user-selected simulation resolution.
_RESOLUTION = 0.75
_FIELDS = (
    "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,"
    "precipitation,snow_depth,soil_moisture_0_to_1cm,cloud_cover,surface_pressure"
)
_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _grid():
    return WeatherSimulationEngine().create_california_grid(resolution=_RESOLUTION).points


def _sample(payload: Dict[str, Any], pt: GeographicPoint, timestamp: str) -> Dict[str, Any]:
    """Match by valid time in UTC, including across Pacific DST transitions."""
    hourly = payload["hourly"]
    index = hourly["time"].index(timestamp)

    def value(name: str, low: float, high: float) -> float:
        v = float(hourly[name][index])
        if not (low <= v <= high):
            raise ValueError(f"Invalid forecast {name}")
        return v

    def optional(name: str, high: float) -> Optional[float]:
        try:
            return value(name, 0, high)
        except (KeyError, TypeError, ValueError, IndexError):
            return None

    elevation = float(payload["elevation"])
    if not math.isfinite(elevation):
        raise ValueError("Invalid forecast elevation")
    weather = AtmosphericConditions(
        temperature=value("temperature_2m", -100, 70),
        humidity=value("relative_humidity_2m", 0, 100),
        wind_speed=value("wind_speed_10m", 0, 150),
        wind_direction=value("wind_direction_10m", 0, 360),
        precipitation=value("precipitation", 0, 500),
        cloud_cover=value("cloud_cover", 0, 100),
        pressure=value("surface_pressure", 300, 1200),
        # Visibility and UV are not requested or published in this map layer.
        visibility=20.0, uv_index=0.0,
    )
    return {
        "lat": pt.latitude, "lon": pt.longitude,
        "climate_zone": CaliforniaGeography.determine_climate_zone(pt),
        "elevation_m": elevation,
        **weather_values(weather),
        "snow_depth_m": optional("snow_depth", 100),
        "soil_moisture_m3_m3": optional("soil_moisture_0_to_1cm", 1),
    }


@lru_cache(maxsize=1)
def _fetch_hour(start: datetime):
    """One successful provider request per UTC cycle per process, across all frames."""
    grid = _grid()
    key = ("statewide", start.isoformat(), _FIELDS, [(p.latitude, p.longitude) for p in grid])
    cached = product_cache.read(key)
    if cached:
        try:
            stamp, data = json.loads(cached)
            fetched = datetime.fromisoformat(stamp)
            if start <= fetched < start + timedelta(hours=1) and isinstance(data, list) and len(data) == len(grid):
                return fetched, data
        except (ValueError, TypeError):
            pass
    response = httpx.get(
        OPEN_METEO_FORECAST_URL,
        params={
            "latitude": ",".join(str(p.latitude) for p in grid),
            "longitude": ",".join(str(p.longitude) for p in grid),
            "hourly": _FIELDS,
            "wind_speed_unit": "ms",
            "forecast_hours": 25,
            "timezone": "GMT",
        },
        timeout=min(config.live_data_timeout_seconds, 8.0),
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list) or len(data) != len(grid):
        raise ValueError("Unexpected number of locations")
    expected = start.strftime("%Y-%m-%dT%H:%M")
    if not any(
        isinstance(row, dict) and isinstance(row.get("hourly"), dict)
        and expected in (row["hourly"].get("time") or []) for row in data
    ):
        raise ValueError("Forecast unavailable for this hour")
    fetched = datetime.now(timezone.utc)
    if all(isinstance(row, dict) and isinstance(row.get("hourly"), dict)
           and expected in (row["hourly"].get("time") or []) for row in data):
        product_cache.write(key, json.dumps([fetched.isoformat(), data]).encode(), 3600)
    return fetched, data


@lru_cache(maxsize=1)
def _load(start: datetime, minute: int):
    """Limit failed loads to once per minute even while scrubbing the timeline."""
    try:
        return _fetch_hour(start)
    except (httpx.HTTPError, OSError, ValueError, TypeError) as error:
        _LOG.warning("Open-Meteo grid unavailable: %s", error)
        return None, []


def live_snapshot(hour: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Never substitute a simulation for an unavailable forecast or missing cell."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = now.replace(minute=0, second=0, microsecond=0)
    valid = start + timedelta(hours=hour)
    timestamp = valid.strftime("%Y-%m-%dT%H:%M")
    points = []
    with _LOCK:
        fetched, data = _load(start, now.minute)
    for row, pt in zip(data, _grid()):
        try:
            points.append(_sample(row, pt, timestamp))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            continue
    status = "live" if len(points) == len(_grid()) else "partial" if points else "unavailable"
    return {
        "status": status,
        "source": "Open-Meteo hourly forecast",
        "source_url": "https://open-meteo.com/",
        "hour": hour,
        "timestamp": valid.astimezone(PACIFIC).isoformat(),
        "fetched_at": fetched.isoformat() if fetched else None,
        "resolution": _RESOLUTION,
        "total_points": len(points),
        "expected_points": len(_grid()),
        "points": points,
    }
