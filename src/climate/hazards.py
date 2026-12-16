"""Hourly, point-scale multi-hazard screens. See docs/hazards.md for assumptions and units."""

import math
from datetime import timedelta
from typing import Annotated, Optional
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .models import AtmosphericConditions
from .snow import rain_fraction, snow_hour

PACIFIC = ZoneInfo("America/Los_Angeles")
Percent = Annotated[float, Field(ge=0, le=100)]
IVT = Annotated[float, Field(ge=0, le=10000)]
PM25 = Annotated[float, Field(ge=0, le=100000)]
Height = Annotated[float, Field(ge=1, le=20000)]
LEVELS = ("unavailable", "low", "elevated", "high", "extreme")


class HazardHour(BaseModel):
    """Compatible with scenario, replay and live timelines. Precipitation ends at timestamp."""

    model_config = ConfigDict(allow_inf_nan=False, extra="ignore")
    timestamp: AwareDatetime
    temperature_c: Optional[float] = Field(None, ge=-90, le=65)
    humidity_pct: Optional[Percent] = None
    wind_speed_ms: Optional[float] = Field(None, ge=0, le=150)
    wind_direction_deg: Optional[float] = Field(None, ge=0, le=360)
    precipitation_mm_hr: Optional[float] = Field(None, ge=0, le=1000)
    streamflow_cms: Optional[float] = Field(None, ge=0, le=1e6)
    rain_15min_mm: Optional[float] = Field(None, ge=0, le=500)
    ivt_kg_m_s: Optional[IVT] = None
    days_since_rain: Optional[int] = Field(None, ge=0, le=10000)
    lightning_probability_pct: Optional[Percent] = None
    thunder_period_pct: Optional[Percent] = None
    precipitation_probability_pct: Optional[Percent] = None
    pm25_ug_m3: Optional[PM25] = None
    mixing_height_m: Optional[Height] = None


class Environment(BaseModel):
    """Scenario inputs held constant unless a matching hourly field is available."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    soil_saturation_pct: Optional[Percent] = None
    snow_water_equivalent_mm: Optional[float] = Field(None, ge=0, le=15000)
    mixed_precipitation: bool = False
    antecedent_rain_24h_mm: Optional[float] = Field(None, ge=0, le=5000)
    streamflow_cms: Optional[float] = Field(None, ge=0, le=1e6)
    bankfull_cms: Optional[float] = Field(None, ge=0.001, le=1e6)
    curve_number: float = Field(75, ge=30, le=98)
    flash_flood_guidance_1h_mm: Optional[float] = Field(None, gt=0.01, le=1000)
    flash_flood_guidance_3h_mm: Optional[float] = Field(None, gt=0.01, le=2000)
    burn_age_months: Optional[float] = Field(None, ge=0, le=2400)
    burn_severity_pct: Optional[Percent] = None
    slope_deg: Optional[float] = Field(None, ge=0, le=90)
    debris_threshold_15min_mm: float = Field(6.35, ge=0.1, le=500)
    drought_category: Optional[int] = Field(None, ge=0, le=4)
    lightning_probability_pct: Optional[Percent] = None
    ivt_kg_m_s: Optional[IVT] = None
    smoke_emission_g_s: Optional[float] = Field(None, ge=0, le=1e7)
    mixing_height_m: Optional[Height] = None
    plume_width_m: float = Field(1000, ge=1, le=500000)
    background_pm25_ug_m3: Optional[PM25] = None


class HazardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    timeline: list[HazardHour] = Field(min_length=1, max_length=168)
    environment: Environment = Field(default_factory=Environment)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    source: str = Field("User-supplied timeline", max_length=250)

    @model_validator(mode="after")
    def validate_time_and_location(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Send both latitude and longitude or neither")
        if any(hour.timestamp.year in {1, 9999} for hour in self.timeline):
            raise ValueError("Dates must allow Pacific time conversion and a full overnight window")
        for a, b in zip(self.timeline, self.timeline[1:]):
            if b.timestamp.timestamp() - a.timestamp.timestamp() != 3600:
                raise ValueError("Use consecutive elapsed hours. Include a timestamp-only row for a missing hour.")
        return self


def _indicator(label, unit, value, cuts, detail, metrics, missing=()):
    level = "unavailable" if value is None else LEVELS[1 + sum(value >= cut for cut in cuts)]
    return {
        "level": level,
        "value": round(value, 3) if value is not None else None,
        "unit": unit,
        "label": label,
        "detail": detail,
        "missing": list(missing),
        "metrics": {k: round(v, 5) if v is not None else None for k, v in metrics.items()},
    }


def _window(values, length):
    tail = values[-length:]
    return sum(tail) if len(tail) == length and None not in tail else None


def _runoff(depth, retention):
    """NRCS event runoff depth in mm at the conventional Ia/S ratio of 0.2."""
    excess = max(0, depth - 0.2 * retention)
    return excess**2 / (excess + retention)


def _water_balance(hours, env):
    """Yield liquid water and runoff increments. An input gap breaks the event water balance."""
    retention = 25400 / env.curve_number - 254
    if env.soil_saturation_pct is not None:
        retention *= 1 - env.soil_saturation_pct / 100
    snow = env.snow_water_equivalent_mm
    depth = env.antecedent_rain_24h_mm or 0
    dry_hours = 0
    for h in hours:
        rain, melt = h.precipitation_mm_hr, None
        if env.snow_water_equivalent_mm is not None:
            if h.temperature_c is None or rain is None or snow is None:
                snow = rain = None
            else:
                step = snow_hour(snow, h.temperature_c, rain, env.mixed_precipitation)
                snow, melt = step.snow_mm, step.melt_mm
                rain = step.rain_mm + melt
        dry_hours = dry_hours + 1 if rain == 0 else 0
        if dry_hours >= 24:
            depth = 0
        if rain is None or depth is None:
            depth = runoff = None
        else:
            runoff = rain if retention == 0 else _runoff(depth + rain, retention) - _runoff(depth, retention)
            depth += rain
        yield rain, melt, snow, runoff


def _flood(water, melt, snow, runoff, env, flow):
    liquid = water[-1]
    three = _window(water, 3)
    flow = flow if flow is not None else env.streamflow_cms
    bank = flow / env.bankfull_cms if env.bankfull_cms and flow is not None else None
    one_limit = env.flash_flood_guidance_1h_mm or 12.7
    three_limit = env.flash_flood_guidance_3h_mm or 25.4
    metrics = {
        "liquid_1h_mm": liquid,
        "liquid_3h_mm": three,
        "liquid_6h_mm": _window(water, 6),
        "liquid_24h_mm": _window(water, 24),
        "runoff_1h_mm": runoff,
        "snowmelt_1h_mm": melt,
        "snow_water_equivalent_mm": snow,
        "bankfull_ratio": bank,
        "threshold_1h_mm": one_limit,
        "threshold_3h_mm": three_limit,
        "streamflow_cms": flow,
        "bankfull_cms": env.bankfull_cms,
    }
    missing = []
    ratios = {}
    if liquid is not None:
        ratios["1 h water input"] = liquid / one_limit
        if three is not None:
            ratios["3 h water input"] = three / three_limit
        if runoff is not None:
            ratios["1 h runoff"] = runoff / 6.35
        else:
            missing.append("continuous liquid inputs")
    else:
        missing.append("hourly precipitation and any required snow inputs")
    if bank is not None:
        ratios["supplied flow / bankfull"] = bank
    elif flow is not None:
        missing.append("bankfull_cms")
    if liquid is None and bank is not None and bank < 1:
        # A normal stage by itself cannot rule out a short-duration rain hazard.
        ratios.clear()
    if not ratios:
        detail = "Missing liquid input. Flow alone cannot rule out flooding."
    else:
        detail = f"Largest ratio from {max(ratios, key=ratios.get)}. No channel routing."
        if not (env.flash_flood_guidance_1h_mm and env.flash_flood_guidance_3h_mm):
            detail += " Uses generic thresholds."
    return _indicator(
        "Flood forcing", "× threshold", max(ratios.values(), default=None), (0.5, 1, 2), detail, metrics, missing
    )


def _debris(hour, env):
    # Rain totals alone cannot resolve a burst. Show the implied intensity only under
    # an explicitly uniform within-hour assumption, alongside the possible upper bound.
    peak = hour.rain_15min_mm
    assumed = peak is None
    rainfall = hour.precipitation_mm_hr
    if env.snow_water_equivalent_mm is not None and rainfall is not None:
        if hour.temperature_c is None:
            rainfall = None
        else:
            rainfall *= rain_fraction(hour.temperature_c, env.mixed_precipitation)
    if assumed and rainfall is not None:
        peak = rainfall / 4
    metrics = {
        "rain_15min_mm": peak,
        "rain_15min_upper_mm": rainfall if assumed else peak,
        "threshold_15min_mm": env.debris_threshold_15min_mm,
        "slope_deg": env.slope_deg,
        "burn_age_months": env.burn_age_months,
        "burn_severity_pct": env.burn_severity_pct,
    }
    missing = [k for k in ("burn_age_months", "burn_severity_pct", "slope_deg") if getattr(env, k) is None]
    if peak is None:
        missing.append("rain_15min_mm or precipitation_mm_hr")
    detail = "Supply scar age, moderate/high severity area, slope and rain."
    value = None
    if not missing:
        # Count site flags separately. Rainfall is required to activate susceptibility.
        flags = sum((env.burn_age_months <= 24, env.burn_severity_pct >= 30, env.slope_deg >= 23))
        metrics["site_flags"] = flags
        value = peak / env.debris_threshold_15min_mm * flags / 3
        if env.burn_severity_pct == 0:
            value = 0
        metrics["screen_if_concentrated"] = (
            rainfall / env.debris_threshold_15min_mm * flags / 3 if assumed and env.burn_severity_pct > 0 else value
        )
        detail = f"{flags}/3 scar factors. " + (
            "Uniform rain assumed. Bursts may be missed." if assumed else "15 min rain supplied."
        )
    return _indicator("Postfire debris forcing", "× screen", value, (0.5, 1, 2), detail, metrics, missing)


def _river(ivt, duration, water):
    metrics = {"ivt_kg_m_s": ivt, "hours_at_or_above_250": duration, "liquid_24h_mm": _window(water, 24)}
    detail = (
        "Vapor transport required. Rain alone cannot identify an atmospheric river."
        if ivt is None
        else f"{duration} consecutive sampled hours at or above 250. Plume geometry unverified."
    )
    return _indicator(
        "Integrated vapor transport",
        "kg/m/s",
        ivt,
        (250, 500, 750),
        detail,
        metrics,
        ["ivt_kg_m_s"] if ivt is None else [],
    )


def _heat(hour):
    temp, rh = hour.temperature_c, hour.humidity_pct
    index = None
    if temp is not None and rh is not None and temp <= 50:
        # The shared heat-index implementation uses only temperature and RH.
        index = AtmosphericConditions(temp, rh, 1013, 0, 0, 0, 0, 10, 0).heat_index
    missing = [k for k in ("temperature_c", "humidity_pct") if getattr(hour, k) is None]
    detail = "Higher of air temperature and shade heat index. Direct sun and activity excluded."
    if temp is None:
        detail = "Air temperature unavailable."
    elif temp > 50:
        detail = "Air temperature only. Outside the heat index screen."
    elif index is None:
        detail = "Air temperature only. Humidity unavailable."
    return _indicator(
        "Heat exposure",
        "°C",
        index if index is not None else temp,
        (32, 38, 43),
        detail,
        {"temperature_c": temp, "humidity_pct": rh, "heat_exposure_c": index},
        missing,
    )


def _night(local, temperatures):
    value = None
    missing = []
    metrics = {}
    detail = "Outside the 22:00–06:00 Pacific overnight window."
    if local.hour >= 22 or local.hour <= 6:
        start = local.replace(hour=22) - timedelta(days=int(local.hour <= 6))
        end = start + timedelta(hours=8)
        # Count actual elapsed hours (including both 01:00s on fall-back nights).
        count = round((end.timestamp() - start.timestamp()) / 3600) + 1
        times = [start.timestamp() + 3600 * hour for hour in range(count)]
        values = [temperatures[t] for t in times if temperatures.get(t) is not None]
        metrics = {
            "sampled_hours": len(values),
            "expected_hours": len(times),
            "sampled_min_c": min(values, default=None),
        }
        if len(values) == len(times):
            value = min(values)
            detail = "Minimum air temperature over the complete 22:00–06:00 Pacific window."
        else:
            missing = ["complete overnight temperatures"]
            detail = f"Partial night with {len(values)}/{len(times)} temperatures. Minimum withheld."
    return _indicator("Overnight minimum", "°C", value, (20, 24, 27), detail, metrics, missing)


def _dry_lightning(hour, env):
    lightning = hour.lightning_probability_pct
    if lightning is None:
        lightning = env.lightning_probability_pct
    pop, rain = hour.precipitation_probability_pct, hour.precipitation_mm_hr
    # A forecast period may span multiple hours. Do not assign hourly lightning odds
    # or calculate joint probability bounds from different temporal supports.
    if lightning is None and hour.thunder_period_pct is not None and rain is not None:
        dry = rain < 2.54
        return _indicator(
            "Thunder potential in a dry hour",
            "%",
            hour.thunder_period_pct if dry else 0,
            (10, 30, 60),
            ("Dry hour. " if dry else "Wetting rain suppresses the dry-hour screen. ")
            + "Uses the NWS period probability of thunder as a proxy. Hourly lightning and ignition odds are unknown.",
            {"thunder_period_pct": hour.thunder_period_pct, "precipitation_mm_hr": rain},
        )
    missing = []
    if lightning is None:
        missing.append("lightning_probability_pct")
    if rain is None:
        missing.append("precipitation_mm_hr")
    metrics = {
        "lightning_probability_pct": lightning,
        "precipitation_mm_hr": rain,
        "precipitation_probability_pct": pop,
    }
    if lightning is not None and pop is not None:
        # Frechet bounds for lightning AND no measurable rain. Measurable rain
        # and a 2.54 mm wetting threshold are different events.
        metrics["lightning_without_measurable_rain_min_pct"] = max(0, lightning - pop)
        metrics["lightning_without_measurable_rain_max_pct"] = min(lightning, 100 - pop)
    value = None
    detail = "A lightning probability and a precipitation scenario are required."
    if not missing:
        value = lightning if rain < 2.54 else 0
        detail = (
            "Lightning probability under the supplied dry hour (<2.54 mm)."
            if rain < 2.54
            else "Wetting threshold met in this scenario. Lightning remains possible."
        )
    return _indicator("Dry lightning scenario", "%", value, (10, 30, 60), detail, metrics, missing)


def _advect(location, bearing, distance_km):
    """Great-circle endpoint from the initial wind bearing of one step."""
    if location is None or distance_km is None:
        return None
    if distance_km == 0:
        return location
    if bearing is None:
        return None
    lat, lon = map(math.radians, location)
    a = math.radians(bearing)
    d = distance_km / 6371.0
    y = math.sin(lat) * math.cos(d) + math.cos(lat) * math.sin(d) * math.cos(a)
    new_lat = math.asin(max(-1, min(1, y)))
    new_lon = lon + math.atan2(math.sin(a) * math.sin(d) * math.cos(lat), math.cos(d) - math.sin(lat) * y)
    return math.degrees(new_lat), (math.degrees(new_lon) + 180) % 360 - 180


def _smoke(hour, env, location):
    wind = hour.wind_speed_ms
    bearing = (hour.wind_direction_deg + 180) % 360 if hour.wind_direction_deg is not None and wind else None
    distance = wind * 3.6 if wind is not None else None
    endpoint = _advect(location, bearing, distance)
    height = hour.mixing_height_m or env.mixing_height_m
    emission = env.smoke_emission_g_s
    background = env.background_pm25_ug_m3
    missing = []
    if location and endpoint is None:
        missing.append("wind vector")
    increment = None
    if emission is not None:
        if height is None:
            missing.append("mixing_height_m")
        if wind is None or wind < 1:
            missing.append("wind of at least 1 m/s")
        elif height is not None:
            increment = emission * 1e6 / (wind * height * env.plume_width_m)
        if background is None:
            missing.append("background_pm25_ug_m3")
    metrics = {
        "transport_bearing_deg": bearing,
        "travel_km": distance,
        "mixing_height_m": height,
        "plume_latitude": endpoint[0] if endpoint else None,
        "plume_longitude": endpoint[1] if endpoint else None,
        "increment_ug_m3": increment,
        "background_pm25_ug_m3": background,
        "ambient_pm25_ug_m3": hour.pm25_ug_m3,
    }
    # Never add a modeled plume to an ambient estimate that may include it already.
    concentration = hour.pm25_ug_m3
    if concentration is not None:
        detail = "Supplied ambient PM2.5. Smoke contribution unknown."
    elif increment is not None and background is not None:
        concentration = increment + background
        detail = "Mixed downwind plume plus background. Assumes uniform flow."
    elif emission is None:
        detail = "Ambient PM2.5 or a plume source model is required."
        missing.append("pm25_ug_m3 or smoke_emission_g_s")
    else:
        detail = "Insufficient dispersion or background data for a total concentration."
    return _indicator("Hourly PM2.5", "µg/m³", concentration, (15, 35, 55), detail, metrics, missing), endpoint


def _compound(hour, env):
    category, days = env.drought_category, hour.days_since_rain
    temp, wind = hour.temperature_c, hour.wind_speed_ms
    missing = [k for k in ("temperature_c", "wind_speed_ms") if getattr(hour, k) is None]
    if category is None and days is None and env.soil_saturation_pct is None:
        missing.append("drought_category, soil_saturation_pct or days_since_rain")
    metrics = {
        "temperature_c": temp,
        "wind_speed_ms": wind,
        "drought_category": category,
        "days_since_rain": days,
        "soil_saturation_pct": env.soil_saturation_pct,
    }
    value = None
    detail = "Heat, wind and dryness inputs required."
    if not missing:
        if category is not None:
            dry, basis = category >= 1, "D1 or worse"
        elif env.soil_saturation_pct is not None:
            dry, basis = env.soil_saturation_pct <= 20, "Soil saturation ≤20% as a proxy"
        else:
            dry, basis = days >= 30, "A ≥30 day dry spell as a proxy"
        value = sum((dry, temp >= 32, wind >= 9))
        detail = f"{basis}, ≥32 °C and ≥9 m/s."
    return _indicator("Concurrent stressors", "of 3", value, (1, 2, 3), detail, metrics, missing)


def outlook(request: HazardRequest) -> dict:
    """Evaluate an hourly series and select the worst available indicator for each hazard."""
    env = request.environment
    location = (request.latitude, request.longitude) if request.latitude is not None else None
    temperatures = {h.timestamp.timestamp(): h.temperature_c for h in request.timeline}
    water, hourly = [], []
    duration = 0
    for h, (rain, melt, snow, runoff) in zip(request.timeline, _water_balance(request.timeline, env)):
        water.append(rain)
        ivt = h.ivt_kg_m_s if h.ivt_kg_m_s is not None else env.ivt_kg_m_s
        duration = duration + 1 if ivt is not None and ivt >= 250 else 0
        smoke, location = _smoke(h, env, location)
        hazards = {
            "flash_flood": _flood(water, melt, snow, runoff, env, h.streamflow_cms),
            "atmospheric_river": _river(ivt, duration if ivt is not None else None, water),
            "debris_flow": _debris(h, env),
            "heat": _heat(h),
            "overnight_heat": _night(h.timestamp.astimezone(PACIFIC), temperatures),
            "dry_lightning": _dry_lightning(h, env),
            "smoke": smoke,
            "compound": _compound(h, env),
        }
        hourly.append({"timestamp": h.timestamp.isoformat(), "hazards": hazards})

    summary = {}
    for key in hourly[0]["hazards"]:
        available = [row for row in hourly if row["hazards"][key]["value"] is not None]
        if available:
            # Rank by the unrounded severity band before comparing displayed values.
            row = max(available, key=lambda r: (LEVELS.index(r["hazards"][key]["level"]), r["hazards"][key]["value"]))
        else:
            # A partial night carries more useful diagnostics than a daytime placeholder.
            row = next((r for r in hourly if r["hazards"][key]["missing"]), hourly[0])
        summary[key] = {**row["hazards"][key], "timestamp": row["timestamp"], "available_hours": len(available)}
    return {
        "source": request.source,
        "hourly": hourly,
        "summary": summary,
        "limitations": [
            "Experimental point screens. Follow official NWS, evacuation and air-quality guidance.",
            "Threshold bands have no calibrated event probabilities. Missing inputs are not evidence of safety.",
            "Storm runoff is unrouted. Atmospheric river geometry and debris-flow runout are unknown.",
            "Dry lightning depends on supplied odds and the assumed rain. Hourly PM2.5 is not an AQI.",
        ],
    }
