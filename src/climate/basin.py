"""Experimental hourly water accounting with linear routing, independent of point warnings."""

import math

from .hazards import HazardRequest, outlook
from .snow import snow_hour


def route(request: HazardRequest, area_km2, storage_mm, travel_h, *, initial_discharge_cms=0.0):
    """Explicit uniform rainfall, soil bucket, degree-day melt and one linear reservoir."""
    env = request.environment
    if env.soil_saturation_pct is None or env.snow_water_equivalent_mm is None:
        raise ValueError("Supply starting soil saturation and snow water equivalent")
    if not (0 < area_km2 <= 100000 and 0 < storage_mm <= 5000 and 0.1 <= travel_h <= 720):
        raise ValueError("Invalid basin geometry")
    soil = storage_mm * env.soil_saturation_pct / 100
    snow = env.snow_water_equivalent_mm
    fraction = -math.expm1(-1 / travel_h)
    if not 0 <= initial_discharge_cms <= 1e6:
        raise ValueError("Invalid outlet flow")
    # Choose storage so that an otherwise dry first interval reproduces Q0.
    reservoir = 3.6 * initial_discharge_cms / (area_km2 * fraction)
    if not math.isfinite(reservoir) or reservoir > 1e5:
        raise ValueError("Initial channel storage exceeds the model range")
    initial_channel = reservoir
    supplied = soil + snow + reservoir
    scar = (
        0
        if env.burn_age_months is None or env.burn_severity_pct is None
        else (0.65 * env.burn_severity_pct / 100 * math.exp(-env.burn_age_months / 24))
    )
    series = []
    cumulative = 0.0
    peak = 0.0
    checks = outlook(request)
    for h, screen in zip(request.timeline, checks["hourly"]):
        t, p = h.temperature_c, h.precipitation_mm_hr
        if t is None or p is None:
            raise ValueError("Missing temperature or precipitation")
        supplied += p
        step = snow_hour(snow, t, p, env.mixed_precipitation)
        rain_on_snow = step.rain_mm if snow > 0 else 0.0
        snow, melt = step.snow_mm, step.melt_mm
        water = step.rain_mm + melt
        infiltration = min(storage_mm - soil, water * (1 - scar))
        soil += infiltration
        et = min(soil, 0.005 * max(t, 0))
        soil -= et
        supplied -= et
        reservoir += water - infiltration
        discharge = reservoir * fraction
        reservoir -= discharge
        cumulative += discharge
        flow = discharge * area_km2 / 3.6
        peak = max(peak, flow)
        series.append(
            dict(
                time=h.timestamp.isoformat(),
                soil_mm=soil,
                deficit_mm=storage_mm - soil,
                snow_mm=snow,
                melt_mm=melt,
                snowfall_mm=step.snowfall_mm,
                rain_mm=step.rain_mm,
                balance_error_mm=supplied - (soil + snow + reservoir + cumulative),
                evaporation_mm=et,
                stored_runoff_mm=reservoir,
                routed_mm=discharge,
                discharge_cms=flow,
                peak_cms=peak,
                cumulative_m3=cumulative * area_km2 * 1000,
                rain_on_snow_mm=rain_on_snow,
                infiltration_mm=infiltration,
                point_screens={k: s["level"] for k, s in screen["hazards"].items()},
            )
        )
    return dict(
        series=series,
        initial_channel_mm=initial_channel,
        phase="linear_0_2_c" if env.mixed_precipitation else "threshold_0_c",
        limitations="Uniform forcing and no ongoing baseflow. Point screens remain separate. Scenario only.",
    )
