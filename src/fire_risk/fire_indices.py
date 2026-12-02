"""
Peer-reviewed wildfire weather indices and surface fire behavior models.

Implements:
- Canadian Forest Fire Weather Index (FWI) System (Van Wagner 1987):
  FFMC, DMC, DC, ISI, BUI, FWI, and Daily Severity Rating (DSR)
- Fosberg Fire Weather Index (FFWI) (Fosberg 1978)
- Hot-Dry-Windy Index (HDW) (Srock et al. 2018)
- NWS Red Flag Warning criteria
- Rothermel (1972) surface fire spread rate, Byram (1959) fireline intensity &
  flame length, and Anderson (1983) elliptical perimeter growth with GeoJSON output
"""

import math
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple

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
    Standard Scott & Burgan (2005) / Anderson (1982) fuel bed parameters for
    Rothermel (1972) surface fire spread modeling (SI units).
    """

    code: str
    name: str
    fuel_load_1hr: float       # Oven-dry 1-hr fine fuel load w0 (kg/m²)
    sav_ratio: float           # Surface-area-to-volume ratio sigma (1/m)
    fuel_bed_depth: float      # Fuel bed depth delta (m)
    moisture_extinction: float # Dead fuel moisture of extinction Mx (fraction, e.g. 0.25)
    heat_content: float        # Low heat content h (kJ/kg, typically ~18600)
    wind_adjustment: float     # Midflame-to-10m wind adjustment factor (WAF)


# California vegetation types mapped to standard Scott & Burgan fuel models
ROTHERMEL_FUEL_MODELS: Dict[str, RothermelFuelModel] = {
    "chaparral": RothermelFuelModel(
        code="SH7",
        name="Very High Load, Dry Climate Shrub (California Chaparral)",
        fuel_load_1hr=1.55,
        sav_ratio=4920.0,
        fuel_bed_depth=1.80,
        moisture_extinction=0.18,
        heat_content=19500.0,
        wind_adjustment=0.50,
    ),
    "grassland": RothermelFuelModel(
        code="GR2",
        name="Moderately Coarse Continuous Annual Grass",
        fuel_load_1hr=0.45,
        sav_ratio=6560.0,
        fuel_bed_depth=0.35,
        moisture_extinction=0.15,
        heat_content=18600.0,
        wind_adjustment=0.45,
    ),
    "oak_woodland": RothermelFuelModel(
        code="TU1",
        name="Light Load Dry Climate Timber-Grass-Shrub (Oak Woodland)",
        fuel_load_1hr=0.85,
        sav_ratio=5250.0,
        fuel_bed_depth=0.45,
        moisture_extinction=0.20,
        heat_content=18600.0,
        wind_adjustment=0.35,
    ),
    "coniferous_forest": RothermelFuelModel(
        code="TU5",
        name="Very High Load, Dry Climate Timber-Shrub (Sierra Mixed Conifer)",
        fuel_load_1hr=1.80,
        sav_ratio=4920.0,
        fuel_bed_depth=0.60,
        moisture_extinction=0.25,
        heat_content=19000.0,
        wind_adjustment=0.30,
    ),
    "desert_shrub": RothermelFuelModel(
        code="SH1",
        name="Low Load Dry Climate Shrub (Mojave/Sonoran Scrub)",
        fuel_load_1hr=0.35,
        sav_ratio=5580.0,
        fuel_bed_depth=0.30,
        moisture_extinction=0.15,
        heat_content=18000.0,
        wind_adjustment=0.55,
    ),
    "agricultural": RothermelFuelModel(
        code="GR1",
        name="Short Sparse Dry Crop/Stubble",
        fuel_load_1hr=0.22,
        sav_ratio=7200.0,
        fuel_bed_depth=0.15,
        moisture_extinction=0.15,
        heat_content=17500.0,
        wind_adjustment=0.40,
    ),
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
    """
    Calculate Fine Fuel Moisture Code (FFMC, 0-101) per Van Wagner (1987).
    """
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

    # Equilibrium moisture content for drying (Ed) and wetting (Ew)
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
    """
    Calculate Fosberg Fire Weather Index (0-100) per Fosberg (1978).
    Widely used across California for Santa Ana and Diablo wind fire danger.
    """
    t_f = temp_c * 9.0 / 5.0 + 32.0
    rh = max(0.0, min(100.0, rh_pct))
    u_mph = max(0.0, wind_ms * 2.23694)

    # Equilibrium moisture content m (%)
    if rh < 10.0:
        m = 0.03229 + 0.281073 * rh - 0.000578 * rh * t_f
    elif rh <= 50.0:
        m = 2.22749 + 0.160107 * rh - 0.01478 * t_f
    else:
        m = 21.0606 + 0.005565 * (rh ** 2) - 0.00035 * rh * t_f - 0.483199 * rh

    m = max(0.0, m)
    ratio = m / 30.0
    eta = 1.0 - 2.0 * ratio + 1.5 * (ratio ** 2) - 0.5 * (ratio ** 3)
    eta = max(0.0, eta)

    ffwi = eta * math.sqrt(1.0 + u_mph ** 2) / 0.3002
    return float(max(0.0, min(100.0, ffwi)))


def calculate_hdw_index(vpd_kpa: float, wind_ms: float) -> float:
    """
    Calculate Hot-Dry-Windy Index (HDW, hPa * m/s) per Srock et al. (2018).
    HDW = VPD (hPa) * wind speed (m/s).
    """
    vpd_hpa = max(0.0, vpd_kpa * 10.0)
    return float(vpd_hpa * max(0.0, wind_ms))


def evaluate_fire_weather_indices(
    conditions: AtmosphericConditions,
    month: int = 9,
    days_since_rain: int = 14,
) -> FireWeatherIndices:
    """
    Compute the full suite of standard fire weather indices from surface
    atmospheric conditions and antecedent dryness.
    """
    wind_kmh = conditions.wind_speed * 3.6
    rain_24h = conditions.precipitation * 24.0

    # Antecedent fuel codes scaled by days since rain for single-timestep assessments
    prev_ffmc = min(96.0, 72.0 + days_since_rain * 0.9)
    prev_dmc = min(220.0, 15.0 + days_since_rain * 3.2)
    prev_dc = min(750.0, 80.0 + days_since_rain * 7.5)

    ffmc = calculate_ffmc(conditions.temperature, conditions.humidity, wind_kmh, rain_24h, prev_ffmc)
    dmc = calculate_dmc(conditions.temperature, conditions.humidity, rain_24h, month, prev_dmc)
    dc = calculate_dc(conditions.temperature, rain_24h, month, prev_dc)
    isi = calculate_isi(ffmc, wind_kmh)
    bui = calculate_bui(dmc, dc)
    fwi, dsr = calculate_fwi(isi, bui)

    ffwi = calculate_fosberg_ffwi(conditions.temperature, conditions.humidity, conditions.wind_speed)
    hdw = calculate_hdw_index(conditions.vpd_kpa, conditions.wind_speed)

    # NWS California Red Flag Warning criteria:
    # RH <= 15% with sustained 10m wind >= 11.2 m/s (25 mph) OR extreme dry/windy FFWI >= 50
    red_flag = bool(
        (conditions.humidity <= 15.0 and conditions.wind_speed >= 11.2 and conditions.precipitation < 0.2)
        or (conditions.humidity <= 20.0 and conditions.wind_speed >= 13.5 and days_since_rain >= 10)
        or (ffwi >= 55.0 and conditions.precipitation < 0.1)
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
# Rothermel (1972) Surface Fire Spread & Anderson (1983) Elliptical Growth
# ---------------------------------------------------------------------------

def calculate_rothermel_spread(
    ignition_point: GeographicPoint,
    conditions: AtmosphericConditions,
    vegetation_type: str,
    fuel_moisture_pct: float,
    slope_deg: float = 10.0,
    time_hours: float = 24.0,
) -> Dict[str, Any]:
    """
    Calculate surface wildfire spread rate, Byram fireline intensity, flame length,
    suppression difficulty, and Anderson (1983) elliptical perimeter using the
    Rothermel (1972) physical fire spread equations.
    """
    fuel = ROTHERMEL_FUEL_MODELS.get(vegetation_type, ROTHERMEL_FUEL_MODELS["chaparral"])

    # Convert SI fuel parameters to Rothermel English working units internally
    # (Rothermel's empirical constants are defined in lb, ft, BTU, min)
    w0 = fuel.fuel_load_1hr * 0.204816       # kg/m² -> lb/ft²
    sigma = fuel.sav_ratio * 0.3048         # 1/m -> 1/ft
    delta = fuel.fuel_bed_depth * 3.28084   # m -> ft
    h = fuel.heat_content * 0.429923        # kJ/kg -> BTU/lb
    rho_p = 32.0                            # Particle density (lb/ft³)
    s_t = 0.0555                            # Total mineral content
    s_e = 0.01                              # Effective mineral content
    mx = fuel.moisture_extinction
    mf = max(0.02, fuel_moisture_pct / 100.0)

    # Bulk density & packing ratio
    rho_b = w0 / max(delta, 0.05)
    beta = rho_b / rho_p
    beta_op = 3.348 * (sigma ** -0.8189)
    beta_ratio = max(beta / beta_op, 0.01)

    # Reaction velocity Gamma (1/min)
    sigma_15 = sigma ** 1.5
    gamma_max = sigma_15 / (495.0 + 0.0594 * sigma_15)
    a_exp = 133.0 * (sigma ** -0.7913)
    gamma = gamma_max * (beta_ratio ** a_exp) * math.exp(a_exp * (1.0 - beta_ratio))

    # Moisture damping coefficient eta_M (zero if mf >= mx)
    rm = min(mf / mx, 1.0)
    eta_m = max(0.0, 1.0 - 2.59 * rm + 5.11 * (rm ** 2) - 3.52 * (rm ** 3))

    # Mineral damping coefficient eta_s
    eta_s = min(1.0, 0.174 * (s_e ** -0.19))

    # Net fuel loading & Reaction intensity I_R (BTU / (ft² · min))
    w_n = w0 * (1.0 - s_t)
    reaction_intensity = gamma * w_n * h * eta_m * eta_s

    # Propagating flux ratio xi
    xi = math.exp((0.792 + 0.681 * math.sqrt(sigma)) * (beta + 0.1)) / (192.0 + 0.2595 * sigma)

    # Wind factor phi_w (using midflame wind speed in ft/min)
    u_midflame_ms = conditions.wind_speed * fuel.wind_adjustment
    u_fpm = u_midflame_ms * 196.8504
    c_coeff = 7.47 * math.exp(-0.133 * (sigma ** 0.55))
    b_coeff = 0.02526 * (sigma ** 0.54)
    e_coeff = 0.715 * math.exp(-3.59e-4 * sigma)
    phi_w = c_coeff * (max(u_fpm, 0.0) ** b_coeff) * (beta_ratio ** (-e_coeff))

    # Slope factor phi_s
    tan_phi = math.tan(math.radians(max(0.0, min(slope_deg, 55.0))))
    phi_s = 5.275 * (beta ** -0.3) * (tan_phi ** 2)

    # Effective heating number epsilon & heat of preignition Q_ig (BTU/lb)
    epsilon = math.exp(-138.0 / sigma)
    q_ig = 250.0 + 1116.0 * mf

    # Rate of spread R (ft/min) -> convert to m/s
    r_fpm = (reaction_intensity * xi * (1.0 + phi_w + phi_s)) / max(rho_b * epsilon * q_ig, 1e-4)
    # Active precipitation suppresses spread rate
    if conditions.precipitation >= 0.5:
        r_fpm *= max(0.05, 1.0 - conditions.precipitation / 6.0)

    head_spread_rate_ms = max(0.0, r_fpm * 0.00508)
    # Cap at realistic extreme crown/wind-driven California head fire speeds (~3.5 m/s ~ 12.6 km/h)
    head_spread_rate_ms = min(head_spread_rate_ms, 3.5)

    # Byram's Fireline Intensity I_B (kW/m): I_B = H * w * R
    # Convert reaction intensity & residence time tau = 384 / sigma (min)
    tau_min = 384.0 / sigma
    heat_per_unit_area_btu_ft2 = reaction_intensity * tau_min
    i_b_btu_ft_s = (heat_per_unit_area_btu_ft2 * r_fpm) / 60.0
    byram_intensity_kw_m = max(0.0, i_b_btu_ft_s * 3.4613)

    # Byram's Flame Length L_f (m): L_f = 0.0775 * I_B^0.46
    flame_length_m = 0.0775 * (byram_intensity_kw_m ** 0.46) if byram_intensity_kw_m > 0 else 0.0

    # NWCG Suppression Difficulty classification
    if flame_length_m < 1.2:
        suppression = SuppressionDifficulty.DIRECT_HAND_CREW
    elif flame_length_m < 2.4:
        suppression = SuppressionDifficulty.EQUIPMENT_DOZERS
    elif flame_length_m < 3.4:
        suppression = SuppressionDifficulty.CONTROL_PROBLEMS
    else:
        suppression = SuppressionDifficulty.EXTREME_CROWNING

    # Anderson (1983) Elliptical Fire Growth Geometry
    # Length-to-breadth ratio (LB) as a function of midflame wind speed (m/s)
    lb_ratio = min(8.0, 0.936 * math.exp(0.2566 * u_midflame_ms) + 0.461 * math.exp(-0.1548 * u_midflame_ms) - 0.397)
    lb_ratio = max(1.0, lb_ratio)
    eccentricity = math.sqrt(max(0.0, 1.0 - 1.0 / (lb_ratio ** 2)))

    # Head, backing, and flanking spread rates (m/s)
    back_spread_rate_ms = head_spread_rate_ms * ((1.0 - eccentricity) / (1.0 + eccentricity))
    flank_spread_rate_ms = head_spread_rate_ms / lb_ratio

    duration_s = time_hours * 3600.0
    head_dist_m = head_spread_rate_ms * duration_s
    back_dist_m = back_spread_rate_ms * duration_s
    flank_dist_m = flank_spread_rate_ms * duration_s

    # Semi-major axis a and semi-minor axis b of elliptical burned area
    semi_major_m = 0.5 * (head_dist_m + back_dist_m)
    semi_minor_m = flank_dist_m
    spread_area_m2 = math.pi * semi_major_m * semi_minor_m
    spread_area_acres = spread_area_m2 / 4046.8564
    # Ramanujan ellipse perimeter approximation (m)
    h_ell = ((semi_major_m - semi_minor_m) / max(semi_major_m + semi_minor_m, 1e-6)) ** 2
    perimeter_m = math.pi * (semi_major_m + semi_minor_m) * (
        1.0 + (3.0 * h_ell) / (10.0 + math.sqrt(max(0.0, 4.0 - 3.0 * h_ell)))
    )

    # Heading direction: wind blows FROM wind_direction, so fire spreads TOWARD (wind_direction + 180)
    spread_bearing_deg = (conditions.wind_direction + 180.0) % 360.0
    perimeter_geojson = _build_elliptical_perimeter_geojson(
        ignition_point, head_dist_m, back_dist_m, semi_minor_m, spread_bearing_deg
    )

    return {
        "fuel_model": fuel.code,
        "fuel_model_name": fuel.name,
        "vegetation_type": vegetation_type,
        "fuel_moisture_pct": round(fuel_moisture_pct, 2),
        "slope_deg": round(slope_deg, 2),
        "spread_bearing_deg": round(spread_bearing_deg, 1),
        "spread_rate_ms": round(head_spread_rate_ms, 4),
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


def _build_elliptical_perimeter_geojson(
    ignition: GeographicPoint,
    head_m: float,
    back_m: float,
    flank_m: float,
    bearing_deg: float,
    num_vertices: int = 36,
) -> Dict[str, Any]:
    """Generate a GeoJSON Polygon feature for the predicted elliptical fire perimeter."""
    a = max(10.0, 0.5 * (head_m + back_m))
    b = max(10.0, flank_m)
    center_offset = 0.5 * (head_m - back_m)  # Shift ellipse forward along heading from ignition

    theta = math.radians(bearing_deg)  # Clockwise from North
    sin_t, cos_t = math.sin(theta), math.cos(theta)
    meters_per_deg_lat = 111320.0
    meters_per_deg_lon = 111320.0 * max(math.cos(math.radians(ignition.latitude)), 0.1)

    coords: List[List[float]] = []
    for i in range(num_vertices + 1):
        ang = 2.0 * math.pi * (i % num_vertices) / num_vertices
        # Local ellipse coordinates: forward (along heading) and right (crosswind)
        fwd = center_offset + a * math.cos(ang)
        right = b * math.sin(ang)

        # Rotate into East (dx) / North (dy) meters
        dx = fwd * sin_t + right * cos_t
        dy = fwd * cos_t - right * sin_t

        lon = ignition.longitude + dx / meters_per_deg_lon
        lat = ignition.latitude + dy / meters_per_deg_lat
        coords.append([round(lon, 5), round(lat, 5)])

    return {
        "type": "Feature",
        "properties": {
            "bearing_deg": round(bearing_deg, 1),
            "head_distance_m": round(head_m, 1),
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [coords],
        },
    }
