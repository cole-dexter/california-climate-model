"""Experimental hourly water accounting with linear routing, independent of point warnings."""

import math

from .hazards import HazardRequest, outlook


def route(request: HazardRequest, area_km2, storage_mm, travel_h):
    """Explicit uniform rainfall, soil bucket, degree-day melt and one linear reservoir."""
    env = request.environment
    if env.soil_saturation_pct is None or env.snow_water_equivalent_mm is None:
        raise ValueError("Supply starting soil saturation and snow water equivalent")
    if not (0 < area_km2 <= 100000 and 0 < storage_mm <= 5000 and 0.1 <= travel_h <= 720):
        raise ValueError("Invalid basin geometry")
    soil = storage_mm * env.soil_saturation_pct / 100
    snow = env.snow_water_equivalent_mm
    reservoir = 0.0
    fraction = -math.expm1(-1 / travel_h)
    scar = (
        0
        if env.burn_age_months is None or env.burn_severity_pct is None
        else (0.65 * env.burn_severity_pct / 100 * math.exp(-env.burn_age_months / 24))
    )
    series = []
    checks = outlook(request)
    for h, screen in zip(request.timeline, checks["hourly"]):
        t, p = h.temperature_c, h.precipitation_mm_hr
        if t is None or p is None:
            raise ValueError("Missing temperature or precipitation")
        if t <= 0:
            snow += p
            p = 0.0
        melt = min(snow, 3 * max(t, 0) / 24)
        snow -= melt
        water = p + melt
        infiltration = min(storage_mm - soil, water * (1 - scar))
        soil += infiltration
        et = min(soil, 0.005 * max(t, 0))
        soil -= et
        reservoir += water - infiltration
        discharge = reservoir * fraction
        reservoir -= discharge
        series.append(
            dict(
                time=h.timestamp.isoformat(),
                soil_mm=soil,
                deficit_mm=storage_mm - soil,
                snow_mm=snow,
                melt_mm=melt,
                evaporation_mm=et,
                stored_runoff_mm=reservoir,
                routed_mm=discharge,
                discharge_cms=discharge * area_km2 / 3.6,
                point_screens={k: s["level"] for k, s in screen["hazards"].items()},
            )
        )
    return dict(
        series=series,
        limitations="Uniform forcing, empty initial channel, no baseflow. Point screens remain separate. Scenario only.",
    )
