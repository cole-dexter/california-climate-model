"""Shared hourly snow balance for point and basin scenarios."""

from __future__ import annotations

from typing import NamedTuple


class SnowHour(NamedTuple):
    snow_mm: float
    rain_mm: float
    snowfall_mm: float
    melt_mm: float


def rain_fraction(temperature_c: float, mixed: bool = False) -> float:
    """Optional linear transition from all snow at 0 C to all rain at 2 C."""
    if mixed:
        return min(1.0, max(0.0, temperature_c / 2))
    return float(temperature_c > 0)


def snow_hour(snow_mm: float, temperature_c: float, depth_mm: float, mixed: bool = False) -> SnowHour:
    """Split nonnegative precipitation and apply 3 mm per positive degree-day of melt."""
    rain = depth_mm * rain_fraction(temperature_c, mixed)
    snowfall = depth_mm - rain
    available = snow_mm + snowfall
    melt = min(available, 3 * max(0.0, temperature_c) / 24)
    return SnowHour(available - melt, rain, snowfall, melt)
