"""Optional pressure-level and air-quality forecasts for hourly hazard assessment."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import math

import httpx

from ..utils.config import config
from .live_feeds import OPEN_METEO_AIR_QUALITY_URL, OPEN_METEO_FORECAST_URL, PACIFIC

LEVELS = (1000, 975, 950, 925, 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300)
FIELDS = (
    "boundary_layer_height",
    "precipitation_probability",
    "surface_pressure",
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    *(
        f"{field}_{p}hPa"
        for p in LEVELS
        for field in ("temperature", "relative_humidity", "wind_speed", "wind_direction")
    ),
)
_WORKERS = ThreadPoolExecutor(max_workers=6, thread_name_prefix="hazard-weather")


def _reading(hourly, units, index, name, unit, low, high):
    """Do not quietly integrate wind in km/h or assign a missing PM2.5 a zero."""
    try:
        val = hourly[name][index]
        # Provider metadata uses both Unicode micro signs and Greek mu.
        observed_unit = str(units[name]).replace("µ", "μ")
        if observed_unit == unit and isinstance(val, (int, float)) and not isinstance(val, bool) and low <= val <= high:
            return val
    except (TypeError, KeyError, IndexError):
        pass
    return None


def _ivt(hourly, units, index):
    """Surface to 300 hPa water vapour transport magnitude in kg/(m s)."""

    def at(name, unit, low, high):
        return _reading(hourly, units, index, name, unit, low, high)

    surface = at("surface_pressure", "hPa", 450, 1100)
    if surface is None:
        return None
    column = []
    for pressure in (surface, *(p for p in LEVELS if p < surface)):
        suffix = f"{pressure}hPa"
        thermo = "2m" if pressure == surface else suffix
        wind = "10m" if pressure == surface else suffix
        temp = at(f"temperature_{thermo}", "°C", -100, 65)
        rh = at(f"relative_humidity_{thermo}", "%", 0, 100)
        speed = at(f"wind_speed_{wind}", "m/s", 0, 200)
        direction = at(f"wind_direction_{wind}", "°", 0, 360)
        if None in (temp, rh, speed) or (speed and direction is None):
            return None
        vapor = rh / 100 * 6.112 * math.exp(17.67 * temp / (temp + 243.5))
        specific = 0.622 * vapor / (pressure - 0.378 * vapor)
        angle = math.radians(direction or 0)
        column.append((pressure, -specific * speed * math.sin(angle), -specific * speed * math.cos(angle)))
    east = north = 0.0
    for (p0, x0, y0), (p1, x1, y1) in zip(column, column[1:]):
        factor = (p0 - p1) * 100 / (2 * 9.80665)
        east += (x0 + x1) * factor
        north += (y0 + y1) * factor
    result = math.hypot(east, north)
    return round(result, 2) if result <= 10000 else None


@lru_cache(maxsize=128)
def _fetch(url, latitude, longitude, current_hour, bucket):
    air = url == OPEN_METEO_AIR_QUALITY_URL
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "GMT",
        "forecast_hours": 25,
        "hourly": "pm2_5" if air else ",".join(FIELDS),
    }
    if not air:
        params["wind_speed_unit"] = "ms"
    try:
        response = httpx.get(url, params=params, timeout=min(config.live_data_timeout_seconds, 7))
        response.raise_for_status()
        payload = response.json()
        hourly, units = payload["hourly"], payload["hourly_units"]
        stamps = hourly["time"]
        if (
            not isinstance(stamps, list)
            or len(stamps) > 48
            or len(set(stamps)) != len(stamps)
            or current_hour not in stamps
            or payload.get("utc_offset_seconds") != 0
        ):
            return {}
        frames = {}
        for i, stamp in enumerate(stamps):
            if air:
                pm = _reading(hourly, units, i, "pm2_5", "μg/m³", 0, 100000)
                row = {"pm25_ug_m3": pm}
            else:
                row = {
                    "ivt_kg_m_s": _ivt(hourly, units, i),
                    "mixing_height_m": _reading(hourly, units, i, "boundary_layer_height", "m", 1, 20000),
                    "precipitation_probability_pct": _reading(
                        hourly, units, i, "precipitation_probability", "%", 0, 100
                    ),
                }
            frames[stamp] = {k: v for k, v in row.items() if v is not None}
        return frames
    except (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, IndexError):
        return {}


def hazard_weather(latitude, longitude, now=None):
    """Join by UTC valid time even on DST transitions. Cache each feed independently for five minutes."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = now.replace(minute=0, second=0, microsecond=0)
    args = (round(latitude, 4), round(longitude, 4), start.strftime("%Y-%m-%dT%H:%M"), now.minute // 5)
    attempts = [_WORKERS.submit(_fetch, url, *args) for url in (OPEN_METEO_FORECAST_URL, OPEN_METEO_AIR_QUALITY_URL)]
    weather, air = [job.result() for job in attempts]
    timeline = []
    for i in range(25):
        instant = start + timedelta(hours=i)
        stamp = instant.strftime("%Y-%m-%dT%H:%M")
        values = {**weather.get(stamp, {}), **air.get(stamp, {})}
        if values:
            timeline.append({"timestamp": instant.astimezone(PACIFIC).isoformat(), **values})
    complete = len(timeline) == 25 and all(len(row) == 5 for row in timeline)
    return {
        "source": "Open-Meteo hourly weather and CAMS air quality",
        "status": "live" if complete else "partial" if timeline else "unavailable",
        "timeline": timeline,
    }
