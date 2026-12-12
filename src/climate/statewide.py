"""Stateless hazard layers shared by the live and simulated statewide snapshots."""

from time import perf_counter
from typing import Any, Optional

from ..fire_risk.fire_indices import calculate_fosberg_ffwi, calculate_hdw_index
from .atmospheric_physics import AtmosphericPhysics
from .models import AtmosphericConditions

try:
    from _ca_climate_core import statewide_hazards as _native
except (ImportError, OSError):  # Also covers wheels predating the statewide kernel.
    _native = None

FIELDS = ("fosberg_ffwi", "hdw_index", "heat_exposure_c", "wet_bulb_c", "wind_chill_c")
_PHYSICS = AtmosphericPhysics()
_MISSING = (float("nan"),) * 3
Weather = tuple[float, float, float]
Screens = tuple[float, float, float, float, float]


def _weather(point: dict) -> Weather:
    """Keep row positions even if a provider omits a required reading."""
    row = (point.get("temperature_c"), point.get("humidity_pct"), point.get("wind_speed_ms"))
    return _MISSING if None in row else row


def _reference(row: Weather) -> Optional[Screens]:
    """Use the same point physics and input bounds as the weather and hazards APIs."""
    temp, humidity, wind = row
    if not (-100 <= temp <= 70 and 0 <= humidity <= 100 and 0 <= wind <= 150):
        return None
    # Only the first three measurements are needed. Ancillary inputs are unused
    # by VPD, heat and wind chill, and no extra weather is exposed in the response.
    sample = AtmosphericConditions(temp, humidity, 1013, wind, 0, 0, 0, 10, 0)
    return (
        calculate_fosberg_ffwi(temp, sample.humidity, wind),
        calculate_hdw_index(sample.vpd_kpa, wind),
        sample.heat_index if temp <= 50 else temp,
        _PHYSICS.calculate_wet_bulb_temperature(temp, sample.humidity),
        sample.wind_chill,
    )


def _compute(weather: list[Weather], use_rust: bool):
    if use_rust and _native is not None:
        try:
            output = _native(weather)
            if len(output) == len(weather) and all(row is None or len(row) == len(FIELDS) for row in output):
                return output, "rust-rayon"
        except (TypeError, ValueError, RuntimeError, OverflowError):
            # A mismatched extension must never drop or reorder provider cells.
            pass
    return [_reference(row) for row in weather], "python"


def _layers(row: Optional[Screens]) -> dict:
    if row is None:
        return dict.fromkeys(FIELDS)
    # Round only at the response boundary for consistent Python and Rust tie handling.
    ffwi, hdw, heat, wet, chill = row
    return {
        "fosberg_ffwi": round(ffwi, 2),
        "hdw_index": round(hdw, 2),
        "heat_exposure_c": round(heat, 3),
        "wet_bulb_c": round(wet, 2),
        "wind_chill_c": round(chill, 2),
    }


def with_hazard_layers(frame: dict[str, Any], use_rust: bool = True) -> dict[str, Any]:
    """Attach five instantaneous screens without changing the source frame or its coverage."""
    points = frame["points"]
    info = {"hazard_fields": list(FIELDS), "hazard_engine": "unavailable", "hazard_compute_ms": 0.0}
    if not points or frame["status"] == "unavailable":
        return {**frame, **info}

    start = perf_counter()
    rows, engine = _compute([_weather(point) for point in points], use_rust)
    enriched = [{**point, **_layers(row)} for point, row in zip(points, rows)]
    info["hazard_engine"] = engine
    info["hazard_compute_ms"] = round((perf_counter() - start) * 1000, 4)
    return {**frame, **info, "points": enriched}
