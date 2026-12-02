"""
Atmospheric physics calculations for California climate modeling.

Implements peer-reviewed meteorological formulations:
- Non-isothermal hypsometric barometric equation with virtual temperature
- Bolton (1980) saturation vapor pressure, dew point, LCL, and equivalent potential temperature
- Stull (2011) wet-bulb temperature
- Spencer (1971) solar geometry & Kasten-Young (1989) air mass clear-sky insolation
- FAO-56 Penman-Monteith reference evapotranspiration (ET0)
- Logarithmic boundary-layer wind profile with terrain roughness
- Pasquill-Gifford atmospheric stability classification
- Orographic lifting and adiabatic foehn warming/drying
"""

import math
from datetime import datetime
from typing import Dict, Any, Optional, Tuple
from dataclasses import dataclass


@dataclass(frozen=True)
class AtmosphericConstants:
    """Physical constants for atmospheric thermodynamics and radiation."""

    # Gas constants
    R_DRY_AIR: float = 287.058       # J/(kg·K)
    R_WATER_VAPOR: float = 461.495   # J/(kg·K)
    EPSILON: float = 0.62198         # R_d / R_v (ratio of molar masses)

    # Specific heats
    CP_DRY_AIR: float = 1004.67      # J/(kg·K)
    CV_DRY_AIR: float = 717.61       # J/(kg·K)
    KAPPA: float = 0.2857            # R_d / c_p

    # Gravity and standard lapse rates
    GRAVITY: float = 9.80665         # m/s²
    LAPSE_RATE_DRY: float = 0.00976  # K/m (dry adiabatic)
    LAPSE_RATE_STD: float = 0.0065   # K/m (ISA environmental)
    LAPSE_RATE_MOIST: float = 0.0055 # K/m (typical moist adiabatic)

    # Water phase change & radiation
    LATENT_HEAT_VAPORIZATION: float = 2.501e6  # J/kg at 0 C
    LATENT_HEAT_FUSION: float = 3.34e5         # J/kg
    STEFAN_BOLTZMANN: float = 5.670374e-8      # W/(m²·K⁴)
    SOLAR_CONSTANT: float = 1361.0             # W/m² (TSI)
    STANDARD_PRESSURE_PA: float = 101325.0     # Pa


class AtmosphericPhysics:
    """High-accuracy atmospheric physics calculations for climate modeling."""

    # Aerodynamic surface roughness lengths z0 (meters)
    ROUGHNESS_LENGTHS: Dict[str, float] = {
        "ocean": 0.0002,
        "desert": 0.01,
        "grassland": 0.03,
        "agricultural": 0.08,
        "chaparral": 0.25,
        "oak_woodland": 0.60,
        "coniferous_forest": 1.20,
        "urban": 1.00,
    }

    def __init__(self) -> None:
        self.constants = AtmosphericConstants()

    # ------------------------------------------------------------------
    # Pressure, Temperature, and Moisture Thermodynamics
    # ------------------------------------------------------------------

    def calculate_pressure_at_elevation(
        self,
        sea_level_pressure: float,
        elevation: float,
        temperature: float,
        lapse_rate: Optional[float] = None,
    ) -> float:
        """
        Calculate atmospheric pressure at elevation using the non-isothermal
        barometric formula.

        Args:
            sea_level_pressure: Pressure at sea level (Pa)
            elevation: Elevation above sea level (m), can be negative (e.g. Death Valley)
            temperature: Sea-level or reference air temperature (K)
            lapse_rate: Environmental lapse rate (K/m), defaults to ISA 0.0065 K/m

        Returns:
            Atmospheric pressure at elevation (Pa)
        """
        L = self.constants.LAPSE_RATE_STD if lapse_rate is None else lapse_rate
        T0 = max(temperature, 180.0)
        if abs(L) < 1e-7:
            return float(
                sea_level_pressure
                * math.exp(-(self.constants.GRAVITY * elevation) / (self.constants.R_DRY_AIR * T0))
            )
        exponent = self.constants.GRAVITY / (self.constants.R_DRY_AIR * L)
        base = max(1.0 - (L * elevation) / T0, 0.1)
        return float(sea_level_pressure * (base ** exponent))

    def calculate_temperature_at_elevation(
        self,
        sea_level_temp: float,
        elevation: float,
        lapse_rate: Optional[float] = None,
    ) -> float:
        """
        Calculate temperature at elevation using environmental or adiabatic lapse rate.

        Args:
            sea_level_temp: Reference temperature at sea level (K)
            elevation: Elevation above sea level (m)
            lapse_rate: Lapse rate (K/m); defaults to ISA standard 0.0065 K/m

        Returns:
            Temperature at elevation (K)
        """
        if lapse_rate is None:
            lapse_rate = self.constants.LAPSE_RATE_STD
        return float(sea_level_temp - lapse_rate * elevation)

    def saturation_vapor_pressure(self, temperature_k: float) -> float:
        """
        Calculate saturation vapor pressure over liquid water (Pa) via Bolton (1980).
        Accurate to within 0.1% for -30 C <= T <= 50 C.
        """
        t_c = temperature_k - 273.15
        return float(611.2 * math.exp((17.67 * t_c) / (t_c + 243.5)))

    def calculate_relative_humidity(self, temperature: float, dew_point: float) -> float:
        """
        Calculate relative humidity (0-1) from temperature (K) and dew point (K).
        """
        e_sat = self.saturation_vapor_pressure(temperature)
        e_actual = self.saturation_vapor_pressure(dew_point)
        return float(max(0.0, min(1.0, e_actual / e_sat)))

    def calculate_dew_point(self, temperature_k: float, relative_humidity: float) -> float:
        """
        Calculate dew point temperature (K) from temperature (K) and RH (0-1).
        """
        rh = max(min(relative_humidity, 1.0), 1e-4)
        t_c = temperature_k - 273.15
        gamma = math.log(rh) + (17.67 * t_c) / (t_c + 243.5)
        td_c = (243.5 * gamma) / (17.67 - gamma)
        return float(td_c + 273.15)

    def calculate_vpd(self, temperature_k: float, relative_humidity: float) -> float:
        """
        Calculate Vapor Pressure Deficit (Pa) from temperature (K) and RH (0-1).
        VPD is a primary physical driver of wildfire fuel drying and plant stress.
        """
        e_sat = self.saturation_vapor_pressure(temperature_k)
        rh = max(0.0, min(1.0, relative_humidity))
        return float(max(0.0, e_sat * (1.0 - rh)))

    def calculate_mixing_ratio(
        self, temperature_k: float, relative_humidity: float, pressure_pa: float
    ) -> float:
        """Calculate water vapor mixing ratio (kg/kg)."""
        e = self.saturation_vapor_pressure(temperature_k) * max(0.0, min(1.0, relative_humidity))
        denom = max(pressure_pa - e, 100.0)
        return float(self.constants.EPSILON * e / denom)

    def calculate_potential_temperature(self, temperature_k: float, pressure_pa: float) -> float:
        """Calculate potential temperature theta (K) referenced to 1000 hPa."""
        p_ref = 100000.0
        return float(temperature_k * ((p_ref / max(pressure_pa, 1000.0)) ** self.constants.KAPPA))

    def calculate_equivalent_potential_temperature(
        self, temperature_k: float, relative_humidity: float, pressure_pa: float
    ) -> float:
        """
        Calculate equivalent potential temperature theta_e (K) using Bolton (1980).
        """
        rh = max(min(relative_humidity, 1.0), 1e-3)
        w = self.calculate_mixing_ratio(temperature_k, rh, pressure_pa)
        # Lifting condensation level temperature T_L (Bolton 1980 Eq. 22)
        t_l = (1.0 / ((1.0 / (temperature_k - 55.0)) - (math.log(rh) / 2840.0))) + 55.0
        theta_dl = temperature_k * (
            (100000.0 / max(pressure_pa, 1000.0)) ** (0.2854 * (1.0 - 0.28 * w))
        )
        theta_e = theta_dl * math.exp(
            ((3.376 / max(t_l, 150.0)) - 0.00254) * (w * 1000.0) * (1.0 + 0.81 * w)
        )
        return float(theta_e)

    def calculate_lcl_height(self, temperature_k: float, dew_point_k: float) -> float:
        """Calculate Lifting Condensation Level height AGL (m) via Espy's equation."""
        spread = max(0.0, temperature_k - dew_point_k)
        return float(125.0 * spread)

    def calculate_wet_bulb_temperature(self, temperature_c: float, rh_percent: float) -> float:
        """
        Calculate wet-bulb temperature (C) using Stull (2011) empirical formulation.
        Accurate to +/- 0.3 C for standard atmospheric pressure.
        """
        rh = max(5.0, min(100.0, rh_percent))
        t = temperature_c
        tw = (
            t * math.atan(0.151977 * math.sqrt(rh + 8.313659))
            + math.atan(t + rh)
            - math.atan(rh - 1.676331)
            + 0.00391838 * (rh ** 1.5) * math.atan(0.023101 * rh)
            - 4.686035
        )
        return float(tw)

    def calculate_air_density(
        self, temperature_k: float, pressure_pa: float, relative_humidity: float = 0.5
    ) -> float:
        """Calculate moist air density (kg/m³) using virtual temperature."""
        w = self.calculate_mixing_ratio(temperature_k, relative_humidity, pressure_pa)
        t_virtual = temperature_k * (1.0 + 0.61 * w)
        return float(pressure_pa / (self.constants.R_DRY_AIR * t_virtual))

    # ------------------------------------------------------------------
    # Wind Profile & Orographic Effects
    # ------------------------------------------------------------------

    def calculate_wind_correction_for_elevation(
        self,
        surface_wind_speed: float,
        elevation: float,
        terrain: str = "chaparral",
    ) -> float:
        """
        Adjust wind speed for terrain elevation/height using a logarithmic boundary-layer
        profile capped for topographic exposure (mountain ridge speedup).

        Args:
            surface_wind_speed: Reference 10 m wind speed (m/s)
            elevation: Elevation above sea level or height (m)
            terrain: Land-cover roughness class

        Returns:
            Adjusted wind speed (m/s)
        """
        if elevation <= 10.0:
            return float(max(surface_wind_speed, 0.0))

        z0 = self.ROUGHNESS_LENGTHS.get(terrain, 0.1)
        reference_height = 10.0

        # Smooth topographic exposure multiplier for mountain elevations (0-4000 m)
        # Prevents unphysical unbounded log growth at high elevations
        effective_height = min(elevation, 500.0)
        log_factor = math.log(max(effective_height, z0 * 2.0) / z0) / math.log(reference_height / z0)
        # Dampen to realistic California ridge-top speedups (1.0x to ~1.85x)
        damped_factor = 1.0 + 0.28 * (log_factor - 1.0)
        damped_factor = max(0.8, min(damped_factor, 1.9))
        return float(max(surface_wind_speed * damped_factor, 0.0))

    def calculate_foehn_warming(
        self,
        initial_temp_c: float,
        initial_rh: float,
        descent_meters: float,
    ) -> Tuple[float, float]:
        """
        Simulate adiabatic compression warming and drying during downslope
        Santa Ana or Diablo foehn wind events.

        Args:
            initial_temp_c: Starting air temperature aloft/inland (C)
            initial_rh: Starting relative humidity (0-100%)
            descent_meters: Vertical descent distance (m)

        Returns:
            Tuple of (warmed_temp_c, dried_rh_percent)
        """
        descent = max(0.0, descent_meters)
        # Dry adiabatic warming ~ 9.76 C per 1000 m
        new_temp_c = initial_temp_c + self.constants.LAPSE_RATE_DRY * descent

        # Dew point rises only ~2 C per 1000 m of compression
        initial_td_k = self.calculate_dew_point(initial_temp_c + 273.15, initial_rh / 100.0)
        new_td_k = initial_td_k + 0.002 * descent
        new_rh = self.calculate_relative_humidity(new_temp_c + 273.15, new_td_k) * 100.0
        return float(new_temp_c), float(max(3.0, min(100.0, new_rh)))

    # ------------------------------------------------------------------
    # Solar Geometry, Radiation & Evapotranspiration
    # ------------------------------------------------------------------

    def calculate_solar_position(
        self, latitude: float, longitude: float, datetime_obj: datetime
    ) -> Dict[str, float]:
        """
        Calculate solar elevation angle, zenith angle, declination, and air mass
        using Spencer (1971) solar geometry and Kasten & Young (1989) air mass.

        Assumes datetime_obj is in local California solar/standard time (PST = UTC-8)
        if timezone-naive, or uses UTC offset if timezone-aware.
        """
        day_of_year = datetime_obj.timetuple().tm_yday
        # Fractional year (radians)
        gamma = 2.0 * math.pi * (day_of_year - 1) / 365.0

        # Solar declination (Spencer 1971, radians)
        decl = (
            0.006918
            - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma)
            + 0.00148 * math.sin(3 * gamma)
        )

        # Equation of time (minutes)
        eq_time = 229.18 * (
            0.000075
            + 0.001868 * math.cos(gamma)
            - 0.032077 * math.sin(gamma)
            - 0.014615 * math.cos(2 * gamma)
            - 0.040849 * math.sin(2 * gamma)
        )

        # Local solar time
        local_hour = datetime_obj.hour + datetime_obj.minute / 60.0 + datetime_obj.second / 3600.0
        if datetime_obj.tzinfo is not None and datetime_obj.utcoffset() is not None:
            tz_offset_hours = datetime_obj.utcoffset().total_seconds() / 3600.0
        else:
            # Default to Pacific Standard Time (UTC-8) for California naive datetimes
            tz_offset_hours = -8.0

        lstm = 15.0 * tz_offset_hours  # Local standard time meridian (-120 deg for PST)
        time_correction_min = eq_time + 4.0 * (longitude - lstm)
        true_solar_time_h = local_hour + time_correction_min / 60.0
        hour_angle_rad = math.radians(15.0 * (true_solar_time_h - 12.0))

        lat_rad = math.radians(latitude)
        sin_elev = (
            math.sin(lat_rad) * math.sin(decl)
            + math.cos(lat_rad) * math.cos(decl) * math.cos(hour_angle_rad)
        )
        sin_elev = max(-1.0, min(1.0, sin_elev))
        elevation_deg = math.degrees(math.asin(sin_elev))
        zenith_deg = 90.0 - elevation_deg

        # Kasten & Young (1989) relative optical air mass
        if elevation_deg > 0.0:
            air_mass = 1.0 / (
                sin_elev + 0.50572 * ((elevation_deg + 6.07995) ** -1.6364)
            )
        else:
            air_mass = float("inf")

        return {
            "elevation_deg": elevation_deg,
            "zenith_deg": zenith_deg,
            "declination_deg": math.degrees(decl),
            "air_mass": air_mass,
        }

    def calculate_solar_radiation(
        self,
        latitude: float,
        longitude: float,
        elevation: float,
        datetime_obj: Any,
        cloud_cover: float = 0.0,
    ) -> float:
        """
        Calculate surface Global Horizontal Irradiance (W/m²) accounting for
        solar zenith angle, eccentricity, elevation optical depth, and cloud cover
        (Kasten & Czeplak 1980 cloud attenuation).

        Args:
            latitude: Latitude (degrees)
            longitude: Longitude (degrees)
            elevation: Elevation (m)
            datetime_obj: Datetime object
            cloud_cover: Cloud cover fraction (0-1)

        Returns:
            Surface solar radiation (W/m²)
        """
        pos = self.calculate_solar_position(latitude, longitude, datetime_obj)
        elev_deg = pos["elevation_deg"]
        if elev_deg <= 0.0:
            return 0.0

        day_of_year = datetime_obj.timetuple().tm_yday
        # Earth-Sun distance eccentricity correction
        e0 = 1.0 + 0.033 * math.cos(2.0 * math.pi * day_of_year / 365.0)

        # Pressure-adjusted optical air mass for elevation
        pressure_ratio = math.exp(-max(elevation, 0.0) / 8434.5)
        am_corr = pos["air_mass"] * pressure_ratio

        # Meinel & Meinel / Kasten clear-sky transmittance
        transmittance = 0.7 ** (am_corr ** 0.678)
        ghi_clear = (
            self.constants.SOLAR_CONSTANT
            * e0
            * math.sin(math.radians(elev_deg))
            * (0.12 + 0.88 * transmittance)
        )

        # Kasten & Czeplak (1980) cloud attenuation
        c = max(0.0, min(1.0, cloud_cover))
        cloud_factor = 1.0 - 0.75 * (c ** 3.4)

        return float(max(0.0, ghi_clear * cloud_factor))

    def calculate_evapotranspiration(
        self,
        temperature: float,
        humidity: float,
        wind_speed: float,
        solar_radiation: float,
        vegetation_type: str = "grass",
        pressure_pa: float = 101325.0,
    ) -> float:
        """
        Calculate reference/crop evapotranspiration (mm/hour) using the hourly
        FAO-56 Penman-Monteith equation.

        Args:
            temperature: Air temperature (K)
            humidity: Relative humidity (0-1)
            wind_speed: Wind speed at 10 m (m/s), converted to 2 m internally
            solar_radiation: Incoming solar radiation (W/m²)
            vegetation_type: Land cover for crop coefficient Kc
            pressure_pa: Atmospheric pressure (Pa)

        Returns:
            Evapotranspiration rate (mm/hour)
        """
        crop_coeffs = {
            "grass": 1.0,
            "grassland": 0.85,
            "forest": 1.15,
            "coniferous_forest": 1.10,
            "oak_woodland": 0.90,
            "chaparral": 0.55,
            "desert": 0.25,
            "desert_shrub": 0.25,
            "agricultural": 1.05,
        }
        kc = crop_coeffs.get(vegetation_type, 0.85)

        t_c = temperature - 273.15
        rh = max(0.01, min(1.0, humidity))
        p_kpa = pressure_pa / 1000.0

        # Saturation vapor pressure (kPa) & slope of SVP curve Delta (kPa/C)
        es = 0.6108 * math.exp((17.27 * t_c) / (t_c + 237.3))
        ea = es * rh
        vpd = max(0.0, es - ea)
        delta = 4098.0 * es / ((t_c + 237.3) ** 2)

        # Psychrometric constant gamma (kPa/C)
        gamma = 0.000665 * p_kpa

        # Convert 10 m wind speed to 2 m height (FAO-56 Eq. 47)
        u2 = max(0.1, wind_speed * (4.87 / math.log(67.8 * 10.0 - 5.42)))

        # Convert solar radiation (W/m²) to net radiation Rn (MJ/(m²·hour))
        # Albedo ~ 0.23, net longwave ~ 15-25% offset
        rs_mj = solar_radiation * 0.0036
        rn_mj = max(0.0, 0.77 * rs_mj - 0.08)
        g_mj = 0.1 * rn_mj if solar_radiation > 10.0 else 0.5 * rn_mj

        # Hourly FAO-56 Penman-Monteith (mm/hour)
        cd = 0.24 if solar_radiation > 10.0 else 0.96
        numerator = (
            0.408 * delta * (rn_mj - g_mj)
            + gamma * (37.0 / (t_c + 273.0)) * u2 * vpd
        )
        denominator = delta + gamma * (1.0 + cd * u2)

        et0 = max(0.0, numerator / max(denominator, 1e-6))
        return float(et0 * kc)

    def calculate_heat_flux(
        self,
        temperature: float,
        humidity: float,
        wind_speed: float,
        solar_radiation: float,
        pressure_pa: float = 101325.0,
    ) -> Dict[str, float]:
        """
        Calculate surface energy balance heat flux components (W/m²).

        Returns net radiation, latent heat flux (from Penman-Monteith ET),
        ground heat flux, and sensible heat flux as residual.
        """
        albedo = 0.22
        shortwave_net = (1.0 - albedo) * solar_radiation

        # Approximate net longwave radiation (W/m²) using Brunt emissivity
        e_hpa = (self.saturation_vapor_pressure(temperature) * max(0.01, min(1.0, humidity))) / 100.0
        emissivity_atm = min(0.95, 0.52 + 0.065 * math.sqrt(max(e_hpa, 0.1)))
        longwave_net = (emissivity_atm - 0.97) * self.constants.STEFAN_BOLTZMANN * (temperature ** 4)
        net_radiation = shortwave_net + longwave_net

        # Latent heat flux from ET (1 mm/hr = 2.501e6 / 3600 W/m² = 694.7 W/m²)
        et_mm_hr = self.calculate_evapotranspiration(
            temperature, humidity, wind_speed, solar_radiation, "grassland", pressure_pa
        )
        latent_heat = et_mm_hr * (self.constants.LATENT_HEAT_VAPORIZATION / 3600.0)
        ground_heat = 0.10 * net_radiation if solar_radiation > 10.0 else 0.35 * net_radiation
        sensible_heat = net_radiation - latent_heat - ground_heat

        return {
            "net_radiation": float(net_radiation),
            "sensible_heat": float(sensible_heat),
            "latent_heat": float(latent_heat),
            "ground_heat": float(ground_heat),
        }

    def calculate_atmospheric_stability(
        self,
        temperature: float,
        temperature_gradient: float,
        wind_speed: float,
        solar_radiation: float = 400.0,
    ) -> str:
        """
        Calculate Pasquill-Gifford atmospheric stability class (A-F) using
        vertical temperature lapse rate (K/m), wind speed, and insolation.

        Class A: Extremely unstable ... D: Neutral ... F: Moderately stable.
        """
        # Primary classification via vertical temperature gradient (dT/dz in K/m)
        # Dry adiabatic lapse rate is -0.0098 K/m
        if temperature_gradient < -0.019:
            base_idx = 0  # A
        elif temperature_gradient < -0.017:
            base_idx = 1  # B
        elif temperature_gradient < -0.015:
            base_idx = 2  # C
        elif temperature_gradient < -0.005:
            base_idx = 3  # D
        elif temperature_gradient < 0.015:
            base_idx = 4  # E
        else:
            base_idx = 5  # F

        # High winds mechanically mix the boundary layer toward Neutral (D)
        if wind_speed >= 6.0 and base_idx != 3:
            base_idx = 3 if wind_speed >= 10.0 else (base_idx + 3) // 2
        elif solar_radiation >= 600.0 and wind_speed < 3.0 and base_idx > 1:
            base_idx = max(0, base_idx - 1)

        return ["A", "B", "C", "D", "E", "F"][base_idx]

    def calculate_precipitation_probability(
        self,
        humidity: float,
        temperature: float,
        pressure: float,
        wind_speed: float,
    ) -> float:
        """
        Calculate precipitation probability (0-1) from moisture, synoptic pressure
        anomaly, and wind convergence.
        """
        rh = max(0.0, min(1.0, humidity))
        # Moisture threshold: little chance of rain below 50% RH
        moisture_term = max(0.0, (rh - 0.45) / 0.55) ** 2.2

        # Synoptic low-pressure enhancement (below 1013.25 hPa / 101325 Pa)
        pressure_anomaly_hpa = (pressure - self.constants.STANDARD_PRESSURE_PA) / 100.0
        pressure_factor = max(0.4, min(1.8, 1.0 - pressure_anomaly_hpa * 0.045))

        # Frontal / orographic wind forcing
        wind_factor = 1.0 + min(wind_speed / 25.0, 0.4)

        prob = moisture_term * pressure_factor * wind_factor
        return float(min(max(prob, 0.0), 1.0))
