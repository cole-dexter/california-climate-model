"""Opt-in forcing scenarios. Time constants, wind and ember responses are sensitivity parameters."""

from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache
import math
from threading import Lock

import numpy as np

from ..climate.models import AtmosphericConditions, GeographicPoint
from .fire_indices import calculate_fuel_moisture_suite, calculate_rothermel_spread, ROTHERMEL_FUEL_MODELS


class BoundedMemo:
    """Worker-local snapshot store. Writers publish complete entries only."""

    def __init__(self, limit=8):
        self._entries = OrderedDict()
        self._lock = Lock()
        self._limit = limit

    def get(self, key):
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                return self._entries[key]

    def put(self, key, value):
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._limit:
                self._entries.popitem(last=False)

    def clear(self):
        with self._lock:
            self._entries.clear()


def _lagged_fuels(weather):
    """Apply last hour's conditions to the next hour, never tomorrow's weather to today."""
    dead, live = weather[0][1], None
    for conditions, _, measured in weather:
        suite = calculate_fuel_moisture_suite(
            conditions.temperature, conditions.humidity, 21, 9, conditions.precipitation
        )
        if measured is not None:
            dead = measured
        if live is None:
            live = suite["fm_live_woody_pct"]
        yield conditions, dead, live
        target = suite["fm_1hr_pct"]
        dead += (target - dead) * (1.0 - math.exp(-1.0))
        # Slow response to a bounded wetness proxy, not plant phenology.
        live_target = min(130.0, 50.0 + 3.0 * target)
        live += (live_target - live) * (1.0 - math.exp(-1.0 / 120.0))


_WIND = [(s, t) for s in (0.70, 0.85, 1.0, 1.15, 1.30) for t in (-10.0, 0.0, 10.0)]


def _wind_field(grid, weather):
    """Project DEM gradient into downwind and crosswind components for each hour."""
    south, east = np.gradient(grid.elevation, grid.cell_size)
    classes = np.empty((len(weather), *grid.shape), dtype=np.uint8)
    for hour, (conditions, _, _) in enumerate(weather):
        # Meteorological wind is FROM. Positive transverse slope rises to the right.
        angle = math.radians(conditions.wind_direction + 180.0)
        dx, dy = math.sin(angle), -math.cos(angle)
        along = dx * east + dy * south
        across = -dy * east + dx * south
        speed = 2 + np.clip(np.rint(along / 0.12), -2, 2)
        turn = 1 - np.clip(np.rint(across / 0.2), -1, 1)
        classes[hour] = speed * 3 + turn if conditions.wind_speed else 7
    return classes


@lru_cache(maxsize=2048)
def _rates(vegetation, coordinates, weather, wind, direction, dead, live, physical):
    """Share the six fuel-specific rates of each immutable local forcing."""
    temp, rh, pressure, rain, cloud, visibility, uv = weather
    conditions = AtmosphericConditions(temp, rh, pressure, wind, direction, rain, cloud, visibility, uv)
    site = GeographicPoint(*coordinates)
    rows = []
    for veg in vegetation:
        out = calculate_rothermel_spread(
            site,
            conditions,
            veg,
            fuel_moisture_pct=dead,
            live_fuel_moisture_pct=live,
            slope_deg=0.0,
            time_hours=1.0,
            include_perimeter=False,
        )
        distance = 1000.0 * out["max_spotting_km"]
        if physical and distance > 0:
            # Preserve the base model's wind, rain, moisture and flame eligibility.
            propensity = ROTHERMEL_FUEL_MODELS[veg].spotting_propensity
            dryness = max(0.0, min(1.0, (10.0 - dead) / 7.5))
            residence_s = min(300.0, 45.0 * math.sqrt(out["flame_length_m"]))
            envelope = 0.8 * wind * residence_s * propensity * dryness
            distance = min(5000.0, max(distance, envelope))
        rows.append(
            (
                out["spread_rate_ms"],
                out["length_to_breadth_ratio"],
                out["spread_bearing_deg"],
                out["byram_intensity_kw_m"],
                out["flame_length_m"],
                distance,
            )
        )
    return tuple(rows)


def forcing(grid, weather, vegetation, dynamic, terrain, physical):
    """Compile hourly wind-band and fuel rows shared verbatim by both engines."""
    classes = _wind_field(grid, weather) if terrain else None
    factors = _WIND if terrain else [(1.0, 0.0)]
    history = []
    table = []
    transport = [] if physical else None
    coordinates = (grid.point.latitude, grid.point.longitude, grid.point.elevation)
    series = _lagged_fuels(weather) if dynamic else ((c, f, None) for c, f, _ in weather)
    for hour, (conditions, dead, live) in enumerate(series):
        if dynamic:
            history.append({"hour": hour, "dead_pct": round(dead, 3), "live_pct": round(live, 3)})
        inputs = (
            conditions.temperature,
            conditions.humidity,
            conditions.pressure,
            conditions.precipitation,
            conditions.cloud_cover,
            conditions.visibility,
            conditions.uv_index,
        )
        used = set(np.unique(classes[hour])) if terrain else {0}
        for band, (scale, turn) in enumerate(factors):
            speed = conditions.wind_speed * scale
            if physical:
                transport.append(max(0.1, 0.8 * speed))
            if band not in used:
                table.extend([(0.0, 1.0, 0.0, 0.0, 0.0, 0.0)] * len(vegetation))
                continue
            table.extend(
                _rates(
                    vegetation,
                    coordinates,
                    inputs,
                    speed,
                    (conditions.wind_direction + turn) % 360,
                    dead,
                    live,
                    physical,
                )
            )
    return (
        table,
        classes,
        transport,
        {
            "moisture_history": history,
            "wind_speed_factor_min": factors[classes.min()][0] if terrain else 1.0,
            "wind_speed_factor_max": factors[classes.max()][0] if terrain else 1.0,
        },
    )
