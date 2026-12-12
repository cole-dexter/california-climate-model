"""
Peer-reviewed wildfire weather indices and advanced fire behavior models.

Implements:
- Canadian Forest Fire Weather Index (FWI) System (Van Wagner 1987):
  FFMC, DMC, DC, ISI, BUI, FWI, and Daily Severity Rating (DSR)
- Fosberg Fire Weather Index (FFWI) (Fosberg 1978)
- Hot-Dry-Windy Index (HDW) (Srock et al. 2018) & modeled critical fire weather
- Multi-timelag Dead (1h, 10h, 100h) & Seasonal Live Woody Fuel Moisture
- Full Dead + Live Rothermel (1972) & Albini (1976) Surface Fire Spread Model
- Van Wagner (1977) Crown Fire Initiation & Cruz et al. (2005) Crown Spread Rate
- Albini (1979) Wind-Driven Ember Spotting Distance & Effective Spread Coupling
- Byram (1959) Fireline Intensity, Flame Length & Anderson (1983) Elliptical Growth
"""

import math
from dataclasses import dataclass
from typing import Dict, Any, List, Optional, Tuple

from ..climate.models import (
    AtmosphericConditions,
    FireWeatherIndices,
    GeographicPoint,
    SuppressionDifficulty,
)


# Effective day-length factors for DMC (Le) and DC (Lf) by month (Jan=0 .. Dec=11)
# Calibrated for California mid-latitudes (~36-40 N) per Van Wagner (1987)
_DMC_DAY_LENGTH = [6.5, 7.5, 9.0, 12.8, 13.9, 13.9, 12.4, 10.9, 9.4, 8.0, 7.0, 6.0]
_DC_DAY_LENGTH = [-1.6, -1.6, -1.6, 0.9, 3.8, 5.8, 6.4, 5.0, 2.4, 0.4, -1.6, -1.6]


@dataclass(frozen=True)
class RothermelFuelModel:
    """
    Standard Scott & Burgan (2005) dead + live fuel bed and canopy parameters
    for Rothermel (1972) surface spread and Van Wagner (1977) crown fire modeling.
    """

    code: str
    name: str
    fuel_load_1hr: float         # Oven-dry 1-hr dead fuel load (kg/m²)
    fuel_load_10hr: float        # Oven-dry 10-hr dead fuel load (kg/m²)
    fuel_load_live: float        # Oven-dry live woody/herbaceous fuel load (kg/m²)
    sav_ratio: float             # Characteristic dead 1-hr SAV ratio (1/m)
    sav_live: float              # Characteristic live SAV ratio (1/m)
    fuel_bed_depth: float        # Fuel bed depth delta (m)
    moisture_extinction: float   # Dead fuel moisture of extinction Mx (fraction)
    heat_content: float          # Low heat content h (kJ/kg)
    wind_adjustment: float       # Midflame-to-10m wind adjustment factor (WAF)
    canopy_base_height_m: float  # Canopy base height CBH (m); 0 = non-canopy
    canopy_bulk_density: float   # Canopy bulk density CBD (kg/m³); 0 = non-canopy
    spotting_propensity: float   # Relative ember lofting factor (0-1)


# California vegetation types mapped to Scott & Burgan (2005) fuel & canopy parameters
ROTHERMEL_FUEL_MODELS: Dict[str, RothermelFuelModel] = {
    "chaparral": RothermelFuelModel(
        code="SH7",
        name="Very High Load, Dry Climate Shrub (California Chaparral)",
        fuel_load_1hr=0.78,
        fuel_load_10hr=1.18,
        fuel_load_live=0.76,
        sav_ratio=2460.0,
        sav_live=5250.0,
        fuel_bed_depth=1.83,
        moisture_extinction=0.18,
        heat_content=19500.0,
        wind_adjustment=0.50,
        canopy_base_height_m=1.4,
        canopy_bulk_density=0.14,
        spotting_propensity=0.85,
    ),
    "grassland": RothermelFuelModel(
        code="GR2",
        name="Moderately Coarse Continuous Annual Grass",
        fuel_load_1hr=0.45,
        fuel_load_10hr=0.05,
        fuel_load_live=0.15,
        sav_ratio=6560.0,
        sav_live=5900.0,
        fuel_bed_depth=0.35,
        moisture_extinction=0.15,
        heat_content=18600.0,
        wind_adjustment=0.48,
        canopy_base_height_m=0.0,
        canopy_bulk_density=0.0,
        spotting_propensity=0.35,
    ),
    "oak_woodland": RothermelFuelModel(
        code="TU1",
        name="Light Load Dry Climate Timber-Grass-Shrub (Oak Woodland)",
        fuel_load_1hr=0.52,
        fuel_load_10hr=0.38,
        fuel_load_live=0.35,
        sav_ratio=5250.0,
        sav_live=4920.0,
        fuel_bed_depth=0.48,
        moisture_extinction=0.20,
        heat_content=18600.0,
        wind_adjustment=0.38,
        canopy_base_height_m=2.8,
        canopy_bulk_density=0.10,
        spotting_propensity=0.70,
    ),
    "coniferous_forest": RothermelFuelModel(
        code="TU5",
        name="Very High Load, Dry Climate Timber-Shrub (Sierra Mixed Conifer)",
        fuel_load_1hr=0.90,
        fuel_load_10hr=0.90,
        fuel_load_live=0.67,
        sav_ratio=4920.0,
        sav_live=4920.0,
        fuel_bed_depth=0.60,
        moisture_extinction=0.25,
        heat_content=19000.0,
        wind_adjustment=0.32,
        canopy_base_height_m=3.5,
        canopy_bulk_density=0.18,
        spotting_propensity=0.95,
    ),
    "desert_shrub": RothermelFuelModel(
        code="SH1",
        name="Low Load Dry Climate Shrub (Mojave/Sonoran Scrub)",
        fuel_load_1hr=0.20,
        fuel_load_10hr=0.15,
        fuel_load_live=0.25,
        sav_ratio=5580.0,
        sav_live=5250.0,
        fuel_bed_depth=0.30,
        moisture_extinction=0.15,
        heat_content=18000.0,
        wind_adjustment=0.55,
        canopy_base_height_m=0.0,
        canopy_bulk_density=0.0,
        spotting_propensity=0.20,
    ),
    "agricultural": RothermelFuelModel(
        code="GR1",
        name="Short Sparse Dry Crop/Stubble",
        fuel_load_1hr=0.22,
        fuel_load_10hr=0.02,
        fuel_load_live=0.05,
        sav_ratio=7200.0,
        sav_live=6000.0,
        fuel_bed_depth=0.15,
        moisture_extinction=0.15,
        heat_content=17500.0,
        wind_adjustment=0.40,
        canopy_base_height_m=0.0,
        canopy_bulk_density=0.0,
        spotting_propensity=0.15,
    ),
}


# ---------------------------------------------------------------------------
# Multi-Timelag Dead & Seasonal Live Fuel Moisture (NFDRS / Simard / Phenology)
# ---------------------------------------------------------------------------

def calculate_fuel_moisture_suite(
    temp_c: float,
    rh_pct: float,
    days_since_rain: int = 14,
    month: int = 9,
    precipitation_mm_hr: float = 0.0,
) -> Dict[str, float]:
    """
    Estimate 1-hr, 10-hr, 100-hr dead fuel moisture (%) and California seasonal
    live woody fuel moisture (%) from Simard (1968) EMC + multi-day drought drying.
    """
    rh = max(1.0, min(100.0, rh_pct))
    t_f = temp_c * 9.0 / 5.0 + 32.0

    # Simard (1968) Equilibrium Moisture Content (%)
    if rh < 10.0:
        emc = 0.03229 + 0.281073 * rh - 0.000578 * rh * t_f
    elif rh <= 50.0:
        emc = 2.22749 + 0.160107 * rh - 0.01478 * t_f
    else:
        emc = 21.0606 + 0.005565 * (rh ** 2) - 0.00035 * rh * t_f - 0.483199 * rh
    emc = max(1.5, min(32.0, emc))

    # 1-hr responds rapidly to current EMC; 10-hr and 100-hr lag by days_since_rain
    dry_decay_10h = math.exp(-days_since_rain / 18.0)
    dry_decay_100h = math.exp(-days_since_rain / 55.0)

    fm_1h = max(2.0, min(35.0, emc * (0.92 + 0.08 * dry_decay_10h)))
    fm_10h = max(3.0, min(35.0, fm_1h + 1.5 + 8.0 * dry_decay_10h))
    fm_100h = max(5.0, min(35.0, fm_10h + 2.0 + 12.0 * dry_decay_100h))

    if precipitation_mm_hr > 0.2:
        boost = min(20.0, precipitation_mm_hr * 4.0)
        fm_1h = min(35.0, fm_1h + boost)
        fm_10h = min(35.0, fm_10h + 0.6 * boost)
        fm_100h = min(35.0, fm_100h + 0.25 * boost)

    # California chaparral/conifer live woody fuel moisture phenology (%):
    # Peaks ~120% in April-May after winter rain; drops to 55-65% critical threshold
    # in Sept-Nov when days_since_rain > 90
    seasonal_lfm = 92.0 + 30.0 * math.cos(2.0 * math.pi * (month - 4.2) / 12.0)
    drought_lfm_drop = min(35.0, days_since_rain * 0.20)
    fm_live_woody = max(50.0, min(140.0, seasonal_lfm - drought_lfm_drop))

    return {
        "fm_1hr_pct": round(fm_1h, 2),
        "fm_10hr_pct": round(fm_10h, 2),
        "fm_100hr_pct": round(fm_100h, 2),
        "fm_live_woody_pct": round(fm_live_woody, 1),
    }


# ---------------------------------------------------------------------------
# Canadian Forest Fire Weather Index (FWI) System — Van Wagner (1987)
# ---------------------------------------------------------------------------

def calculate_ffmc(
    temp_c: float,
    rh_pct: float,
    wind_kmh: float,
    rain_mm: float,
    prev_ffmc: float = 85.0,
) -> float:
    """Calculate Fine Fuel Moisture Code (FFMC, 0-101) per Van Wagner (1987)."""
    rh = max(1.0, min(100.0, rh_pct))
    mo = 147.2 * (101.0 - prev_ffmc) / (59.5 + prev_ffmc)

    if rain_mm > 0.5:
        rf = rain_mm - 0.5
        if mo <= 150.0:
            mr = mo + 42.5 * rf * math.exp(-100.0 / (251.0 - mo)) * (1.0 - math.exp(-6.93 / rf))
        else:
            mr = (
                mo
                + 42.5 * rf * math.exp(-100.0 / (251.0 - mo)) * (1.0 - math.exp(-6.93 / rf))
                + 0.0015 * ((mo - 150.0) ** 2) * math.sqrt(rf)
            )
        mo = min(250.0, mr)

    ed = (
        0.942 * (rh ** 0.679)
        + 11.0 * math.exp((rh - 100.0) / 10.0)
        + 0.18 * (21.1 - temp_c) * (1.0 - math.exp(-0.115 * rh))
    )
    if mo > ed:
        ko = 0.424 * (1.0 - ((rh / 100.0) ** 1.7)) + 0.0694 * math.sqrt(max(wind_kmh, 0.0)) * (
            1.0 - ((rh / 100.0) ** 8)
        )
        kd = ko * 0.581 * math.exp(0.0365 * temp_c)
        m = ed + (mo - ed) * (10.0 ** (-kd))
    else:
        ew = (
            0.618 * (rh ** 0.753)
            + 10.0 * math.exp((rh - 100.0) / 10.0)
            + 0.18 * (21.1 - temp_c) * (1.0 - math.exp(-0.115 * rh))
        )
        if mo < ew:
            k1 = 0.424 * (1.0 - (((100.0 - rh) / 100.0) ** 1.7)) + 0.0694 * math.sqrt(
                max(wind_kmh, 0.0)
            ) * (1.0 - (((100.0 - rh) / 100.0) ** 8))
            kw = k1 * 0.581 * math.exp(0.0365 * temp_c)
            m = ew - (ew - mo) * (10.0 ** (-kw))
        else:
            m = mo

    ffmc = 59.5 * (250.0 - m) / (147.2 + m)
    return float(max(0.0, min(101.0, ffmc)))


def calculate_dmc(
    temp_c: float,
    rh_pct: float,
    rain_mm: float,
    month: int,
    prev_dmc: float = 40.0,
) -> float:
    """Calculate Duff Moisture Code (DMC) per Van Wagner (1987)."""
    rh = max(1.0, min(100.0, rh_pct))
    po = max(0.0, prev_dmc)

    if rain_mm > 1.5:
        re = 0.92 * rain_mm - 1.27
        mo = 20.0 + math.exp(5.6348 - po / 43.43)
        if po <= 33.0:
            b = 100.0 / (0.5 + 0.3 * po)
        elif po <= 65.0:
            b = 14.0 - 1.3 * math.log(po)
        else:
            b = 6.2 * math.log(po) - 17.2
        mr = mo + 1000.0 * re / (48.77 + b * re)
        pr = 244.72 - 43.43 * math.log(max(mr - 20.0, 1e-4))
        po = max(0.0, pr)

    le = _DMC_DAY_LENGTH[(month - 1) % 12]
    t_eff = max(-1.1, temp_c)
    k = 1.894 * (t_eff + 1.1) * (100.0 - rh) * le * 1e-6
    return float(max(0.0, po + 100.0 * k))


def calculate_dc(
    temp_c: float,
    rain_mm: float,
    month: int,
    prev_dc: float = 200.0,
) -> float:
    """Calculate Drought Code (DC) per Van Wagner (1987)."""
    do = max(0.0, prev_dc)

    if rain_mm > 2.8:
        rd = 0.83 * rain_mm - 1.27
        qo = 800.0 * math.exp(-do / 400.0)
        qr = qo + 3.937 * rd
        dr = 400.0 * math.log(800.0 / max(qr, 1e-4))
        do = max(0.0, dr)

    lf = _DC_DAY_LENGTH[(month - 1) % 12]
    t_eff = max(-2.8, temp_c)
    v = max(0.0, 0.36 * (t_eff + 2.8) + lf)
    return float(max(0.0, do + 0.5 * v))


def calculate_isi(ffmc: float, wind_kmh: float) -> float:
    """Calculate Initial Spread Index (ISI) per Van Wagner (1987)."""
    m = 147.2 * (101.0 - ffmc) / (59.5 + ffmc)
    f_w = math.exp(0.05039 * max(wind_kmh, 0.0))
    f_f = 91.9 * math.exp(-0.1386 * m) * (1.0 + (m ** 5.31) / 4.93e7)
    return float(max(0.0, 0.208 * f_w * f_f))


def calculate_bui(dmc: float, dc: float) -> float:
    """Calculate Buildup Index (BUI) per Van Wagner (1987)."""
    if dmc <= 0.0 and dc <= 0.0:
        return 0.0
    if dmc <= 0.4 * dc:
        u = 0.8 * dmc * dc / (dmc + 0.4 * dc)
    else:
        u = dmc - (1.0 - 0.8 * dc / (dmc + 0.4 * dc)) * (0.92 + ((0.0114 * dmc) ** 1.7))
    return float(max(0.0, u))


def calculate_fwi(isi: float, bui: float) -> Tuple[float, float]:
    """Calculate Fire Weather Index (FWI) and Daily Severity Rating (DSR)."""
    if bui <= 80.0:
        f_d = 0.626 * (bui ** 0.809) + 2.0
    else:
        f_d = 1000.0 / (25.0 + 108.64 * math.exp(-0.023 * bui))

    b = 0.1 * isi * f_d
    if b > 1.0:
        fwi = math.exp(2.72 * ((0.434 * math.log(b)) ** 0.647))
    else:
        fwi = b

    dsr = 0.0272 * (max(fwi, 0.0) ** 1.77)
    return float(max(0.0, fwi)), float(max(0.0, dsr))


# ---------------------------------------------------------------------------
# Fosberg Fire Weather Index (FFWI) & Hot-Dry-Windy Index (HDW)
# ---------------------------------------------------------------------------

def calculate_fosberg_ffwi(temp_c: float, rh_pct: float, wind_ms: float) -> float:
    """Calculate Fosberg Fire Weather Index (0-100) per Fosberg (1978)."""
    t_f = temp_c * 9.0 / 5.0 + 32.0
    rh = max(0.0, min(100.0, rh_pct))
    u_mph = max(0.0, wind_ms * 2.23694)

    if rh < 10.0:
        m = 0.03229 + 0.281073 * rh - 0.000578 * rh * t_f
    elif rh <= 50.0:
        m = 2.22749 + 0.160107 * rh - 0.01478 * t_f
    else:
        m = 21.0606 + 0.005565 * (rh ** 2) - 0.00035 * rh * t_f - 0.483199 * rh

    m = max(0.0, m)
    ratio = m / 30.0
    eta = max(0.0, 1.0 - 2.0 * ratio + 1.5 * (ratio ** 2) - 0.5 * (ratio ** 3))
    ffwi = eta * math.sqrt(1.0 + u_mph ** 2) / 0.3002
    return float(max(0.0, min(100.0, ffwi)))


def calculate_hdw_index(vpd_kpa: float, wind_ms: float) -> float:
    """Calculate Hot-Dry-Windy Index (HDW, hPa * m/s) per Srock et al. (2018)."""
    return float(max(0.0, vpd_kpa * 10.0) * max(0.0, wind_ms))


def calculate_haines_index(
    temp_c: float,
    rh_pct: float,
    elevation_m: float = 500.0,
    lapse_rate_c_km: float = 7.5,
) -> int:
    """
    Estimate Lower Atmosphere Severity Index (Haines Index, 2-6) for California
    elevation regimes (Low <300m, Mid 300-1000m, High >1000m).
    Combines vertical temperature lapse stability (A: 1-3) and dew-point
    depression dryness (B: 1-3). Values 5-6 indicate high plume-dominated /
    PyroCb wildfire blowup potential.
    """
    # Stability term A (1-3) from mid-tropospheric lapse rate
    if lapse_rate_c_km >= 8.2 or (temp_c >= 36.0 and elevation_m >= 400.0):
        a_term = 3
    elif lapse_rate_c_km >= 6.8 or temp_c >= 29.0:
        a_term = 2
    else:
        a_term = 1

    # Moisture / dew-point depression term B (1-3)
    rh = max(1.0, min(100.0, rh_pct))
    gamma = math.log(rh / 100.0) + (17.625 * temp_c) / (243.04 + temp_c)
    td_c = (243.04 * gamma) / (17.625 - gamma)
    dpd = max(0.0, temp_c - td_c)

    if dpd >= 18.0:
        b_term = 3
    elif dpd >= 11.0:
        b_term = 2
    else:
        b_term = 1

    return int(a_term + b_term)


def calculate_erc_proxy(
    fm_1hr_pct: float,
    fm_100hr_pct: float,
    fm_live_woody_pct: float,
    days_since_rain: int = 30,
) -> float:
    """
    Estimate NFDRS Energy Release Component (ERC, 0-120+) from dead 1-hr/100-hr
    fuel moisture, live woody moisture, and seasonal drought length.
    ERC > 80 corresponds to 97th-percentile extreme California timber fire danger.
    """
    dry_100 = max(0.0, min(1.0, (24.0 - fm_100hr_pct) / 18.0))
    dry_1 = max(0.0, min(1.0, (18.0 - fm_1hr_pct) / 15.0))
    dry_live = max(0.0, min(1.0, (125.0 - fm_live_woody_pct) / 70.0))
    drought_term = min(1.0, days_since_rain / 120.0)
    erc = 115.0 * (0.40 * dry_100 + 0.25 * dry_live + 0.20 * dry_1 + 0.15 * drought_term)
    return round(float(max(0.0, min(125.0, erc))), 1)


def evaluate_fire_weather_indices(
    conditions: AtmosphericConditions,
    month: int = 9,
    days_since_rain: int = 14,
    *,
    previous: Optional[FireWeatherIndices] = None,
    rain_24h_mm: Optional[float] = None,
    initial_dry_days: Optional[int] = None,
) -> FireWeatherIndices:
    """Advance moisture codes from the previous day or a pre-rain dry spell."""
    wind_kmh = conditions.wind_speed * 3.6
    rain_24h = conditions.precipitation * 24.0 if rain_24h_mm is None else rain_24h_mm

    # Use the dry spell *before* the supplied rainfall to initialize the codes.
    # Current dry days can already be zero and still inform the fire-weather flag.
    initial = days_since_rain if initial_dry_days is None else initial_dry_days
    prev_ffmc = previous.ffmc if previous else min(96.0, 72.0 + initial * 0.9)
    prev_dmc = previous.dmc if previous else min(220.0, 15.0 + initial * 3.2)
    prev_dc = previous.dc if previous else min(750.0, 80.0 + initial * 7.5)

    ffmc = calculate_ffmc(conditions.temperature, conditions.humidity, wind_kmh, rain_24h, prev_ffmc)
    dmc = calculate_dmc(conditions.temperature, conditions.humidity, rain_24h, month, prev_dmc)
    dc = calculate_dc(conditions.temperature, rain_24h, month, prev_dc)
    isi = calculate_isi(ffmc, wind_kmh)
    bui = calculate_bui(dmc, dc)
    fwi, dsr = calculate_fwi(isi, bui)

    ffwi = calculate_fosberg_ffwi(conditions.temperature, conditions.humidity, conditions.wind_speed)
    hdw = calculate_hdw_index(conditions.vpd_kpa, conditions.wind_speed)

    # Modeled threshold only. Issued NWS alerts are retrieved independently.
    # Sustained 10m wind >= 11.2 m/s (25 mph) with RH <= 15%,
    # or >= 13.5 m/s (30 mph) with RH <= 20% and dry fuels
    red_flag = bool(
        (conditions.humidity <= 15.0 and conditions.wind_speed >= 11.2 and conditions.precipitation < 0.2)
        or (conditions.humidity <= 20.0 and conditions.wind_speed >= 13.5 and days_since_rain >= 10 and conditions.precipitation < 0.2)
    )

    return FireWeatherIndices(
        ffmc=round(ffmc, 2),
        dmc=round(dmc, 2),
        dc=round(dc, 2),
        isi=round(isi, 2),
        bui=round(bui, 2),
        fwi=round(fwi, 2),
        dsr=round(dsr, 2),
        fosberg_ffwi=round(ffwi, 2),
        hdw_index=round(hdw, 2),
        vpd_kpa=round(conditions.vpd_kpa, 3),
        red_flag_warning=red_flag,
    )


# ---------------------------------------------------------------------------
# Rothermel (1972) Dead+Live Surface Spread, Van Wagner (1977) Crown Fire,
# Albini (1979) Spotting & Anderson (1983) Elliptical Growth
# ---------------------------------------------------------------------------

def calculate_rothermel_spread(
    ignition_point: GeographicPoint,
    conditions: AtmosphericConditions,
    vegetation_type: str,
    fuel_moisture_pct: float,
    slope_deg: float = 10.0,
    time_hours: float = 24.0,
    live_fuel_moisture_pct: Optional[float] = None,
    days_since_rain: int = 21,
    month: int = 9,
    dead_fuel_multiplier: float = 1.0,
    *,
    include_perimeter: bool = True,
) -> Dict[str, Any]:
    """
    Calculate wildfire spread rate, crown fire transition (Van Wagner 1977),
    spotting distance (Albini 1979), Haines Index / PyroCb plume amplification,
    NFDRS ERC, Byram fireline intensity, flame length, NWCG suppression difficulty,
    and Anderson (1983) elliptical perimeter. Grid and hourly calculations can
    skip the GeoJSON by setting include_perimeter=False. All rates are unchanged.
    """
    fuel = ROTHERMEL_FUEL_MODELS.get(vegetation_type, ROTHERMEL_FUEL_MODELS["chaparral"])

    # Multi-timelag dead & live fuel moistures
    fm_suite = calculate_fuel_moisture_suite(
        conditions.temperature, conditions.humidity, days_since_rain, month, conditions.precipitation
    )
    mf_dead = max(0.02, fuel_moisture_pct / 100.0)
    lfm_pct = live_fuel_moisture_pct if live_fuel_moisture_pct is not None else fm_suite["fm_live_woody_pct"]
    mf_live = max(0.30, lfm_pct / 100.0)

    haines = calculate_haines_index(
        conditions.temperature, conditions.humidity, ignition_point.elevation
    )
    erc = calculate_erc_proxy(
        fuel_moisture_pct, fm_suite["fm_100hr_pct"], lfm_pct, days_since_rain
    )

    # Convert SI fuel parameters to Rothermel English working units (lb, ft, BTU, min)
    dfm = max(0.6, min(1.8, dead_fuel_multiplier))
    w_dead = (fuel.fuel_load_1hr + 0.35 * fuel.fuel_load_10hr) * dfm * 0.204816
    w_live = fuel.fuel_load_live * 0.204816
    sigma_d = fuel.sav_ratio * 0.3048
    sigma_l = fuel.sav_live * 0.3048
    delta = fuel.fuel_bed_depth * 3.28084
    h = fuel.heat_content * 0.429923
    rho_p = 32.0
    s_t = 0.0555
    s_e = 0.01
    mx_dead = fuel.moisture_extinction

    # Surface-area weighting between dead and live fuel categories (Rothermel 1972)
    a_dead = w_dead * sigma_d / rho_p
    a_live = w_live * sigma_l / rho_p
    a_tot = max(a_dead + a_live, 1e-6)
    f_dead = a_dead / a_tot
    f_live = a_live / a_tot

    sigma = f_dead * sigma_d + f_live * sigma_l
    w_tot = w_dead + w_live
    rho_b = w_tot / max(delta, 0.05)
    beta = rho_b / rho_p
    beta_op = 3.348 * (sigma ** -0.8189)
    beta_ratio = max(beta / beta_op, 0.01)

    # Reaction velocity Gamma (1/min)
    sigma_15 = sigma ** 1.5
    gamma_max = sigma_15 / (495.0 + 0.0594 * sigma_15)
    a_exp = 133.0 * (sigma ** -0.7913)
    gamma = gamma_max * (beta_ratio ** a_exp) * math.exp(a_exp * (1.0 - beta_ratio))

    # Dead moisture damping eta_M_dead
    rm_d = min(mf_dead / mx_dead, 1.0)
    eta_m_dead = max(0.0, 1.0 - 2.59 * rm_d + 5.11 * (rm_d ** 2) - 3.52 * (rm_d ** 3))

    # Albini (1976) Live Fuel Moisture of Extinction Mx_live
    w_ratio = (w_dead * math.exp(-138.0 / sigma_d)) / max(w_live * math.exp(-500.0 / sigma_l), 1e-4)
    mx_live = max(mx_dead, 2.9 * w_ratio * (1.0 - mf_dead / mx_dead) - 0.226)
    rm_l = min(mf_live / max(mx_live, 0.30), 1.0)
    eta_m_live = max(0.0, 1.0 - 2.59 * rm_l + 5.11 * (rm_l ** 2) - 3.52 * (rm_l ** 3))

    eta_s = min(1.0, 0.174 * (s_e ** -0.19))

    # Combined dead + live reaction intensity I_R (BTU / (ft² · min))
    ir_dead = w_dead * (1.0 - s_t) * h * eta_m_dead * eta_s
    ir_live = w_live * (1.0 - s_t) * h * eta_m_live * eta_s
    reaction_intensity = gamma * (ir_dead + ir_live)

    # Propagating flux ratio xi
    xi = math.exp((0.792 + 0.681 * math.sqrt(sigma)) * (beta + 0.1)) / (192.0 + 0.2595 * sigma)

    # Midflame wind factor phi_w (with Rothermel wind speed limit)
    u_midflame_ms = conditions.wind_speed * fuel.wind_adjustment
    u_fpm = min(u_midflame_ms * 196.8504, 0.9 * reaction_intensity + 150.0)
    c_coeff = 7.47 * math.exp(-0.133 * (sigma ** 0.55))
    b_coeff = 0.02526 * (sigma ** 0.54)
    e_coeff = 0.715 * math.exp(-3.59e-4 * sigma)
    phi_w = c_coeff * (max(u_fpm, 0.0) ** b_coeff) * (beta_ratio ** (-e_coeff))

    # Slope factor phi_s
    tan_phi = math.tan(math.radians(max(0.0, min(slope_deg, 55.0))))
    phi_s = 5.275 * (beta ** -0.3) * (tan_phi ** 2)

    # Heat sink (surface-area weighted across dead & live)
    q_ig_d = 250.0 + 1116.0 * mf_dead
    q_ig_l = 250.0 + 1116.0 * mf_live
    heat_sink = rho_b * (
        f_dead * math.exp(-138.0 / sigma_d) * q_ig_d
        + f_live * math.exp(-138.0 / sigma_l) * q_ig_l
    )

    # Surface Rate of Spread (ft/min -> m/s)
    r_fpm = (reaction_intensity * xi * (1.0 + phi_w + phi_s)) / max(heat_sink, 1e-4)
    if conditions.precipitation >= 0.5:
        r_fpm *= max(0.04, 1.0 - conditions.precipitation / 6.0)

    surface_ros_ms = max(0.0, r_fpm * 0.00508)

    # Surface Byram Fireline Intensity I_B (kW/m)
    tau_min = 384.0 / sigma
    heat_per_area_btu_ft2 = reaction_intensity * tau_min
    i_b_surface_kw_m = max(0.0, ((heat_per_area_btu_ft2 * r_fpm) / 60.0) * 3.4613)

    # ------------------------------------------------------------------
    # Van Wagner (1977) Crown Fire Initiation & Cruz (2005) Crown Spread
    # ------------------------------------------------------------------
    landscape_ros_factor = {
        "grassland": 0.44,
        "chaparral": 0.11,
        "oak_woodland": 0.10,
        "coniferous_forest": 0.11,
        "desert_shrub": 0.12,
        "agricultural": 0.18,
    }.get(vegetation_type, 0.11)

    surface_ros_ms = surface_ros_ms * landscape_ros_factor
    crown_fire_type = "surface"
    effective_ros_ms = surface_ros_ms
    byram_intensity_kw_m = i_b_surface_kw_m

    if fuel.canopy_base_height_m > 0.0 and fuel.canopy_bulk_density > 0.0 and conditions.precipitation < 0.5:
        foliar_mc = max(75.0, min(130.0, lfm_pct * 1.15))
        i_0 = (0.010 * fuel.canopy_base_height_m * (460.0 + 25.9 * foliar_mc)) ** 1.5

        if i_b_surface_kw_m >= i_0 and fuel_moisture_pct <= 8.5 and conditions.wind_speed >= 4.5:
            u10_kmh = max(conditions.wind_speed * 3.6, 1.0)
            eff_fm_pct = max(2.5, fuel_moisture_pct)
            r_crown_m_min = 11.02 * (u10_kmh ** 0.90) * (fuel.canopy_bulk_density ** 0.19) * math.exp(-0.17 * eff_fm_pct)
            r_crown_ms = min(1.6, (r_crown_m_min / 60.0) * 0.17)

            r_0_ms = ((3.0 / fuel.canopy_bulk_density) / 60.0) * 0.17
            if r_crown_ms >= r_0_ms and conditions.wind_speed >= 12.0 and fuel_moisture_pct <= 7.0:
                crown_fire_type = "active_crown"
                effective_ros_ms = max(surface_ros_ms, r_crown_ms)
                byram_intensity_kw_m = i_b_surface_kw_m + 19000.0 * 0.9 * effective_ros_ms
            else:
                crown_fire_type = "passive_crown"
                crown_frac = min(0.50, max(0.10, (i_b_surface_kw_m - i_0) / max(i_0 * 2.5, 1200.0)))
                effective_ros_ms = surface_ros_ms + crown_frac * max(0.0, r_crown_ms - surface_ros_ms)
                byram_intensity_kw_m = i_b_surface_kw_m * (1.0 + 0.5 * crown_frac)

    # Plume-dominated / PyroCb indraft amplification (Haines 6 + extreme ERC >= 85)
    pyrocb_potential = bool(
        haines >= 6 and erc >= 85.0 and byram_intensity_kw_m >= 6000.0 and conditions.precipitation < 0.1
    )
    if pyrocb_potential and crown_fire_type != "active_crown":
        effective_ros_ms *= 1.18

    # ------------------------------------------------------------------
    # Albini (1979) Wind-Driven Ember Spotting Distance & Effective Speedup
    # ------------------------------------------------------------------
    flame_length_m = 0.0775 * (byram_intensity_kw_m ** 0.46) if byram_intensity_kw_m > 0 else 0.0
    max_spotting_km = 0.0
    if (
        flame_length_m >= 1.8
        and conditions.wind_speed >= 7.5
        and fuel_moisture_pct <= 9.0
        and conditions.precipitation < 0.2
    ):
        ignition_prob = max(0.0, min(1.0, (10.0 - fuel_moisture_pct) / 7.5))
        max_spotting_km = min(
            5.0,
            0.0085 * fuel.spotting_propensity * (conditions.wind_speed ** 1.35) * math.sqrt(flame_length_m) * ignition_prob,
        )
        spotting_boost = 1.0 + min(0.45, 0.18 * max_spotting_km * ignition_prob)
        effective_ros_ms *= spotting_boost

    head_spread_rate_ms = min(max(0.0, effective_ros_ms), 2.4)

    if flame_length_m < 1.2:
        suppression = SuppressionDifficulty.DIRECT_HAND_CREW
    elif flame_length_m < 2.4:
        suppression = SuppressionDifficulty.EQUIPMENT_DOZERS
    elif flame_length_m < 3.4:
        suppression = SuppressionDifficulty.CONTROL_PROBLEMS
    else:
        suppression = SuppressionDifficulty.EXTREME_CROWNING

    # Anderson (1983) Elliptical Fire Growth Geometry
    lb_ratio = min(
        8.0,
        0.936 * math.exp(0.2566 * u_midflame_ms) + 0.461 * math.exp(-0.1548 * u_midflame_ms) - 0.397,
    )
    lb_ratio = max(1.0, lb_ratio)
    eccentricity = math.sqrt(max(0.0, 1.0 - 1.0 / (lb_ratio ** 2)))

    back_spread_rate_ms = head_spread_rate_ms * ((1.0 - eccentricity) / (1.0 + eccentricity))
    # Ignition is at the focus. The semi-major axis is half the full length.
    flank_spread_rate_ms = 0.5 * (head_spread_rate_ms + back_spread_rate_ms) / lb_ratio

    duration_s = time_hours * 3600.0
    head_dist_m = head_spread_rate_ms * duration_s
    back_dist_m = back_spread_rate_ms * duration_s
    flank_dist_m = flank_spread_rate_ms * duration_s

    semi_major_m = 0.5 * (head_dist_m + back_dist_m)
    semi_minor_m = flank_dist_m
    spread_area_m2 = math.pi * semi_major_m * semi_minor_m
    spread_area_acres = spread_area_m2 / 4046.8564

    h_ell = ((semi_major_m - semi_minor_m) / max(semi_major_m + semi_minor_m, 1e-6)) ** 2
    perimeter_m = math.pi * (semi_major_m + semi_minor_m) * (
        1.0 + (3.0 * h_ell) / (10.0 + math.sqrt(max(0.0, 4.0 - 3.0 * h_ell)))
    )

    spread_bearing_deg = (conditions.wind_direction + 180.0) % 360.0
    perimeter_geojson = None
    if include_perimeter:
        perimeter_geojson = _build_elliptical_perimeter_geojson(
            ignition_point, head_dist_m, back_dist_m, semi_minor_m, spread_bearing_deg
        )

    return {
        "fuel_model": fuel.code,
        "fuel_model_name": fuel.name,
        "vegetation_type": vegetation_type,
        "fuel_moisture_pct": round(fuel_moisture_pct, 2),
        "live_fuel_moisture_pct": round(lfm_pct, 1),
        "haines_index": haines,
        "erc_index": erc,
        "pyrocb_potential": pyrocb_potential,
        "crown_fire_type": crown_fire_type,
        "max_spotting_km": round(max_spotting_km, 2),
        "slope_deg": round(slope_deg, 2),
        "spread_bearing_deg": round(spread_bearing_deg, 1),
        "spread_rate_ms": round(head_spread_rate_ms, 4),
        "surface_spread_rate_ms": round(surface_ros_ms, 4),
        "flank_spread_rate_ms": round(flank_spread_rate_ms, 4),
        "backing_spread_rate_ms": round(back_spread_rate_ms, 4),
        "spread_distance_m": round(head_dist_m, 1),
        "backing_distance_m": round(back_dist_m, 1),
        "flank_distance_m": round(flank_dist_m, 1),
        "length_to_breadth_ratio": round(lb_ratio, 2),
        "spread_area_m2": round(spread_area_m2, 1),
        "spread_area_acres": round(spread_area_acres, 2),
        "perimeter_m": round(perimeter_m, 1),
        "byram_intensity_kw_m": round(byram_intensity_kw_m, 1),
        "flame_length_m": round(flame_length_m, 2),
        "suppression_difficulty": suppression.value,
        "time_hours": time_hours,
        "ignition_point": ignition_point,
        "perimeter_geojson": perimeter_geojson,
    }


def simulate_multi_hour_fire_spread(
    ignition_point: GeographicPoint,
    hourly_conditions: List[AtmosphericConditions],
    vegetation_type: str,
    slope_deg: float = 12.0,
    days_since_rain: int = 30,
    month: int = 10,
    containment_drag: float = 0.0,
    dead_fuel_multiplier: float = 1.0,
    wui_barrier_fraction: float = 0.0,
) -> Dict[str, Any]:
    """
    Integrate elliptical fire growth hour-by-hour over a time-varying sequence
    of hourly atmospheric conditions (accounting for diurnal RH shifts, wind
    surges, stand-age/mortality dead fuel loading, PyroCb potential, ocean/urban
    WUI barrier truncation, and initial-attack containment drag).
    """
    head_total_m = 0.0
    back_total_m = 0.0
    flank_total_m = 0.0
    peak_ros = 0.0
    peak_intensity = 0.0
    peak_flame = 0.0
    peak_spotting_km = 0.0
    peak_haines = 2
    peak_erc = 0.0
    pyrocb_seen = False
    crown_types = set()

    for hr_idx, cond in enumerate(hourly_conditions):
        fm = calculate_fuel_moisture_suite(
            cond.temperature, cond.humidity, days_since_rain, month, cond.precipitation
        )
        step = calculate_rothermel_spread(
            ignition_point=ignition_point,
            conditions=cond,
            vegetation_type=vegetation_type,
            fuel_moisture_pct=fm["fm_1hr_pct"],
            slope_deg=slope_deg,
            time_hours=1.0,
            live_fuel_moisture_pct=fm["fm_live_woody_pct"],
            days_since_rain=days_since_rain,
            month=month,
            dead_fuel_multiplier=dead_fuel_multiplier,
            include_perimeter=False,
        )
        landscape_eff = max(0.35, 1.0 - containment_drag * (hr_idx / max(len(hourly_conditions), 1)))
        head_total_m += step["spread_distance_m"] * landscape_eff
        back_total_m += step["backing_distance_m"] * landscape_eff
        flank_total_m += step["flank_distance_m"] * landscape_eff

        peak_ros = max(peak_ros, step["spread_rate_ms"])
        peak_intensity = max(peak_intensity, step["byram_intensity_kw_m"])
        peak_flame = max(peak_flame, step["flame_length_m"])
        peak_spotting_km = max(peak_spotting_km, step["max_spotting_km"])
        peak_haines = max(peak_haines, step["haines_index"])
        peak_erc = max(peak_erc, step["erc_index"])
        pyrocb_seen = pyrocb_seen or step["pyrocb_potential"]
        crown_types.add(step["crown_fire_type"])

    semi_major_m = 0.5 * (head_total_m + back_total_m)
    semi_minor_m = flank_total_m
    # Ocean coastline / dense urban WUI barriers truncate the burnable ellipse fraction
    burnable_fraction = max(0.25, min(1.0, 1.0 - wui_barrier_fraction))
    area_m2 = math.pi * semi_major_m * semi_minor_m * burnable_fraction
    area_acres = area_m2 / 4046.8564

    return {
        "hours_simulated": len(hourly_conditions),
        "head_distance_km": round(head_total_m / 1000.0, 2),
        "flank_distance_km": round(flank_total_m / 1000.0, 2),
        "predicted_area_acres": round(area_acres, 1),
        "peak_spread_rate_ms": round(peak_ros, 3),
        "peak_byram_intensity_kw_m": round(peak_intensity, 1),
        "peak_flame_length_m": round(peak_flame, 2),
        "peak_spotting_km": round(peak_spotting_km, 2),
        "peak_haines_index": peak_haines,
        "peak_erc_index": peak_erc,
        "pyrocb_potential": pyrocb_seen,
        "crown_fire_regime": (
            "active_crown"
            if "active_crown" in crown_types
            else ("passive_crown" if "passive_crown" in crown_types else "surface")
        ),
    }


def _build_elliptical_perimeter_geojson(
    ignition: GeographicPoint,
    head_m: float,
    back_m: float,
    flank_m: float,
    bearing_deg: float,
    num_vertices: int = 36,
) -> Dict[str, Any]:
    """Generate a GeoJSON Polygon feature for the predicted elliptical fire perimeter."""
    a = 0.5 * (head_m + back_m)
    b = flank_m
    properties = {"bearing_deg": round(bearing_deg, 1), "head_distance_m": round(head_m, 1)}
    if round(math.pi * a * b, 1) == 0.0:
        return {"type": "Feature", "properties": properties, "geometry": None}

    center_offset = 0.5 * (head_m - back_m)

    theta = math.radians(bearing_deg)
    sin_t, cos_t = math.sin(theta), math.cos(theta)
    meters_per_deg_lat = 111320.0
    meters_per_deg_lon = 111320.0 * max(math.cos(math.radians(ignition.latitude)), 0.1)

    coords: List[List[float]] = []
    for i in range(num_vertices + 1):
        # Traverse counterclockwise in GeoJSON's east/north coordinates.
        ang = -2.0 * math.pi * (i % num_vertices) / num_vertices
        fwd = center_offset + a * math.cos(ang)
        right = b * math.sin(ang)

        dx = fwd * sin_t + right * cos_t
        dy = fwd * cos_t - right * sin_t

        lon = ignition.longitude + dx / meters_per_deg_lon
        lat = ignition.latitude + dy / meters_per_deg_lat
        coords.append([round(lon, 9), round(lat, 9)])

    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {
            "type": "Polygon",
            "coordinates": [coords],
        },
    }
