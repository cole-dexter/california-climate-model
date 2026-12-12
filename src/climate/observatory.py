"""Time-aligned point, comparison and map weather for the observatory."""

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from itertools import islice
from typing import Any, Dict, Iterator, Optional
from zoneinfo import ZoneInfo

from ..fire_risk.fire_indices import evaluate_fire_weather_indices
from .geography import CaliforniaGeography
from .models import AtmosphericConditions, FireWeatherIndices, GeographicPoint
from .weather_engine import WeatherSimulationEngine, forecast_hour

PACIFIC = ZoneInfo("America/Los_Angeles")
_ENGINE = WeatherSimulationEngine()


def scenario_start(month: Optional[int]) -> datetime:
    """Anchor idealized scenarios to a fixed non-leap calendar at 3 pm Pacific."""
    if month is None:
        return datetime.now(PACIFIC).replace(hour=15, minute=0, second=0, microsecond=0)
    return datetime(2025, month, 15, 15, tzinfo=PACIFIC)


def state_at_hour(seed: int, hour: int) -> Dict[str, float]:
    """Use one regional weather frame in both point diagnostics and the map."""
    return next(islice(_ENGINE.synoptic_states(seed=seed), hour, None))


def location(point: GeographicPoint) -> Dict[str, Any]:
    slope, aspect = CaliforniaGeography.calculate_slope_and_aspect(point)
    return {
        "latitude": point.latitude,
        "longitude": point.longitude,
        "elevation_m": round(point.elevation, 1),
        "slope_deg": slope,
        "aspect_deg": aspect,
        "climate_zone": CaliforniaGeography.determine_climate_zone(point),
        "vegetation_type": CaliforniaGeography.determine_vegetation_type(point),
    }


def weather_values(cond: AtmosphericConditions) -> Dict[str, Any]:
    return {
        "temperature_c": cond.temperature,
        "humidity_pct": cond.humidity,
        "wind_speed_ms": cond.wind_speed,
        "wind_direction_deg": cond.wind_direction,
        "precipitation_mm_hr": cond.precipitation,
        "vpd_kpa": round(cond.vpd_kpa, 3),
        "weather_condition": cond.weather_condition.value,
        "cloud_cover_pct": cond.cloud_cover,
        "pressure_hpa": cond.pressure,
    }


@dataclass(frozen=True)
class ScenarioStep:
    hour: int
    time: datetime
    conditions: AtmosphericConditions
    indices: FireWeatherIndices
    dry_days: int
    rain_24h_mm: float

    def as_dict(self) -> Dict[str, Any]:
        return {
            "hour": self.hour,
            "timestamp": self.time.isoformat(),
            **weather_values(self.conditions),
            "uv_index": self.conditions.uv_index,
            "days_since_rain": self.dry_days,
            "rain_24h_mm": round(self.rain_24h_mm, 2),
            "fwi": self.indices.fwi,
            "fosberg_ffwi": self.indices.fosberg_ffwi,
            "critical_fire_weather": self.indices.red_flag_warning,
            "ffmc": self.indices.ffmc,
            "dmc": self.indices.dmc,
            "dc": self.indices.dc,
        }


def scenario_steps(
    point: GeographicPoint,
    scenario: str,
    month: Optional[int],
    seed: int,
    days_since_rain: int,
    hours: int = 24,
) -> Iterator[ScenarioStep]:
    """Estimate hourly fire weather without advancing *daily* moisture codes every hour."""
    start = scenario_start(month)
    forecast = _ENGINE.generate_weather_forecast(point, start, hours, scenario=scenario, seed=seed)
    indices = []
    last_rain = -24 * days_since_rain
    for hour, cond in enumerate(forecast.conditions):
        ts = forecast_hour(start, hour)
        if cond.precipitation >= 0.2:
            last_rain = hour
        dry_days = (hour - last_rain) // 24
        # Hourly rain amounts are for the hour ending at the timestamp.
        # Pre-simulation rain is unknown, so only sum available hours.
        rain = sum(c.precipitation for c in forecast.conditions[max(0, hour - 23):hour + 1])
        idx = evaluate_fire_weather_indices(
            cond, month=ts.month, days_since_rain=dry_days,
            initial_dry_days=days_since_rain,
            previous=indices[hour - 24] if hour >= 24 else None, rain_24h_mm=rain,
        )
        indices.append(idx)
        yield ScenarioStep(hour, ts, cond, idx, dry_days, rain)


@lru_cache(maxsize=8)
def _snapshot_sites(resolution: float) -> tuple[tuple[GeographicPoint, str], ...]:
    """Reuse only the static state mask, elevations and zones when scrubbing the map."""
    grid = _ENGINE.create_california_grid(resolution=resolution, mask_to_state=True)
    return tuple((point, _ENGINE.determine_climate_zone(point)) for point in grid.points)


def simulated_snapshot(
    resolution: float, scenario: str, month: Optional[int], seed: int, hour: int,
) -> Dict[str, Any]:
    """Advance regional weather once for the whole map, then evaluate local effects."""
    ts = forecast_hour(scenario_start(month), hour)
    state = state_at_hour(seed, hour)
    points = []
    for pt, zone in _snapshot_sites(resolution):
        cond = _ENGINE.simulate_weather_conditions(pt, ts, zone, scenario, synoptic_state=state)
        points.append({
            "lat": pt.latitude, "lon": pt.longitude,
            "elevation_m": round(pt.elevation, 1), "climate_zone": zone,
            **weather_values(cond),
            "snow_depth_m": None,
            "soil_moisture_m3_m3": None,
        })

    return {
        "status": "simulated",
        "source": "California scenario model",
        "timestamp": ts.isoformat(),
        "hour": hour,
        "scenario": scenario,
        "seed": seed,
        "resolution": resolution,
        "total_points": len(points),
        "points": points,
    }
