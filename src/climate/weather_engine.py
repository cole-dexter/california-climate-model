"""
Weather simulation engine for California climate modeling.

Features:
- 8 NOAA-calibrated California climate zones + smooth analytical DEM
- Physically coherent diurnal, seasonal, and AR(1) synoptic weather evolution
- California meteorological phenomena: Marine Layer, Delta Breeze, Santa Ana /
  Diablo foehn winds, Atmospheric Rivers, and Summer Heat Domes
- CMIP6 climate projection scenarios (SSP2-4.5 / SSP5-8.5 for 2050 and 2100)
"""

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Dict, Any, Iterator, Tuple, Optional
import numpy as np

from .models import (
    GeographicPoint,
    AtmosphericConditions,
    ClimateGrid,
    WeatherForecast,
    ClimateSimulation,
    ClimateScenario,
)
from .atmospheric_physics import AtmosphericPhysics
from .geography import CaliforniaClimateZones, CaliforniaGeography
from ..utils.config import config
from ..utils.logging import ClimateModelLogger


def forecast_hour(start: datetime, hour: int) -> datetime:
    """Advance elapsed hours even when local time skips or repeats an hour."""
    delta = timedelta(hours=hour)
    if start.tzinfo is None:
        return start + delta
    return (start.astimezone(timezone.utc) + delta).astimezone(start.tzinfo)


# Scenario perturbations applied to baseline California weather physics
SCENARIO_CONFIGS: Dict[str, Dict[str, Any]] = {
    ClimateScenario.BASELINE.value: {
        "name": "Historical Baseline (1991-2020 Normal)",
        "description": "Calibrated California climatological normal with realistic synoptic variability.",
        "temp_delta_c": 0.0,
        "rh_delta_pct": 0.0,
        "wind_multiplier": 1.0,
        "precip_multiplier": 1.0,
        "pressure_anomaly_hpa": 0.0,
        "offshore_foehn": False,
        "marine_layer_boost": 0.0,
    },
    ClimateScenario.SANTA_ANA.value: {
        "name": "Santa Ana Wind Event (Southern California)",
        "description": "Strong offshore NE foehn winds from Great Basin high pressure with adiabatic warming and extreme drying (RH < 15%).",
        "temp_delta_c": 6.5,
        "rh_delta_pct": -38.0,
        "wind_multiplier": 2.9,
        "precip_multiplier": 0.0,
        "pressure_anomaly_hpa": 4.5,
        "offshore_foehn": True,
        "forced_wind_dir": 45.0,  # NE offshore
        "marine_layer_boost": -1.0,
    },
    ClimateScenario.DIABLO_WIND.value: {
        "name": "Diablo Wind Event (Northern California / Bay Area)",
        "description": "Hot, dry NE/NNE downslope winds across Sierra foothills, North Bay, and East Bay hills.",
        "temp_delta_c": 5.5,
        "rh_delta_pct": -35.0,
        "wind_multiplier": 2.7,
        "precip_multiplier": 0.0,
        "pressure_anomaly_hpa": 3.5,
        "offshore_foehn": True,
        "forced_wind_dir": 30.0,  # NNE offshore
        "marine_layer_boost": -1.0,
    },
    ClimateScenario.ATMOSPHERIC_RIVER.value: {
        "name": "Atmospheric River (AR4 / Pineapple Express)",
        "description": "Subtropical moisture plume bringing intense coastal & orographic Sierra precipitation and gale-force southerly winds.",
        "temp_delta_c": 2.0,
        "rh_delta_pct": 28.0,
        "wind_multiplier": 2.1,
        "precip_multiplier": 6.5,
        "pressure_anomaly_hpa": -16.0,
        "offshore_foehn": False,
        "forced_wind_dir": 215.0,  # SW moist onshore
        "marine_layer_boost": 0.5,
    },
    ClimateScenario.HEAT_DOME.value: {
        "name": "Subtropical High Pressure Heat Dome",
        "description": "Stalled 500 hPa ridge causing extreme inland & mountain heatwaves and elevated VPD.",
        "temp_delta_c": 9.5,
        "rh_delta_pct": -18.0,
        "wind_multiplier": 0.8,
        "precip_multiplier": 0.0,
        "pressure_anomaly_hpa": 6.0,
        "offshore_foehn": False,
        "marine_layer_boost": -0.5,
    },
    ClimateScenario.MARINE_LAYER.value: {
        "name": "Deep Coastal Marine Layer (June Gloom)",
        "description": "Strong Pacific upwelling and coastal stratus/fog intrusion cooling coastal California.",
        "temp_delta_c": -3.5,
        "rh_delta_pct": 18.0,
        "wind_multiplier": 1.15,
        "precip_multiplier": 0.1,
        "pressure_anomaly_hpa": 1.5,
        "offshore_foehn": False,
        "forced_wind_dir": 285.0,  # WNW onshore
        "marine_layer_boost": 1.0,
    },
    ClimateScenario.SSP2_45_2050.value: {
        "name": "CMIP6 SSP2-4.5 Mid-Century (2050)",
        "description": "Intermediate emissions pathway: +1.8 C warming, slight drying, elevated summer VPD.",
        "temp_delta_c": 1.8,
        "rh_delta_pct": -4.0,
        "wind_multiplier": 1.05,
        "precip_multiplier": 0.96,
        "pressure_anomaly_hpa": 0.5,
        "offshore_foehn": False,
        "marine_layer_boost": -0.1,
    },
    ClimateScenario.SSP5_85_2050.value: {
        "name": "CMIP6 SSP5-8.5 Mid-Century (2050)",
        "description": "High emissions pathway: +2.6 C warming, drier summers, heightened fire weather.",
        "temp_delta_c": 2.6,
        "rh_delta_pct": -6.5,
        "wind_multiplier": 1.08,
        "precip_multiplier": 0.92,
        "pressure_anomaly_hpa": 0.8,
        "offshore_foehn": False,
        "marine_layer_boost": -0.2,
    },
    ClimateScenario.SSP5_85_2100.value: {
        "name": "CMIP6 SSP5-8.5 End-of-Century (2100)",
        "description": "High emissions end-of-century: +4.8 C warming, -15% effective moisture, extreme fire season extension.",
        "temp_delta_c": 4.8,
        "rh_delta_pct": -11.0,
        "wind_multiplier": 1.12,
        "precip_multiplier": 0.85,
        "pressure_anomaly_hpa": 1.2,
        "offshore_foehn": False,
        "marine_layer_boost": -0.3,
    },
}


class WeatherSimulationEngine:
    """Main weather simulation engine for California climate modeling."""

    def __init__(self, seed: Optional[int] = None) -> None:
        self.physics = AtmosphericPhysics()
        self.geography = CaliforniaGeography()
        self.logger = ClimateModelLogger("weather_engine")
        self.climate_zones = CaliforniaClimateZones()
        self.seed = seed
        self._stations: Optional[List[Dict[str, Any]]] = None

    def load_weather_stations(self) -> List[Dict[str, Any]]:
        """Load calibrated California weather station metadata from data/."""
        if self._stations is not None:
            return self._stations

        station_file = Path(config.data_dir) / "california_weather_stations.json"
        if station_file.exists():
            with open(station_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                self._stations = data.get("weather_stations", [])
        else:
            self._stations = []
        return self._stations

    def create_california_grid(
        self, resolution: float = 0.1, mask_to_state: bool = True
    ) -> ClimateGrid:
        """
        Create a spatial grid covering California with specified resolution.

        Args:
            resolution: Grid resolution in degrees
            mask_to_state: If True, filter points to California's state boundary polygon

        Returns:
            ClimateGrid object
        """
        bounds = dict(config.california_bounds)
        lats = np.arange(bounds["south"], bounds["north"] + 1e-9, resolution)
        lons = np.arange(bounds["west"], bounds["east"] + 1e-9, resolution)

        points: List[GeographicPoint] = []
        for lat in lats:
            for lon in lons:
                lat_f, lon_f = round(float(lat), 4), round(float(lon), 4)
                if mask_to_state and not self.geography.is_in_california(lat_f, lon_f):
                    continue
                elevation = self._estimate_elevation(lat_f, lon_f)
                points.append(GeographicPoint(lat_f, lon_f, elevation))

        return ClimateGrid(points=points, resolution=resolution, bounds=bounds)

    def _estimate_elevation(self, latitude: float, longitude: float) -> float:
        """Estimate elevation (m) using the California analytical DEM."""
        return self.geography.estimate_elevation(latitude, longitude)

    def determine_climate_zone(self, point: GeographicPoint) -> str:
        """Determine the California climate zone for a given geographic point."""
        return self.geography.determine_climate_zone(point)

    def get_scenarios(self) -> Dict[str, Dict[str, Any]]:
        """Return metadata for all supported weather and CMIP6 climate scenarios."""
        return {
            key: {
                "id": key,
                "name": val["name"],
                "description": val["description"],
                "temp_delta_c": val["temp_delta_c"],
                "rh_delta_pct": val["rh_delta_pct"],
                "wind_multiplier": val["wind_multiplier"],
                "precip_multiplier": val["precip_multiplier"],
            }
            for key, val in SCENARIO_CONFIGS.items()
        }

    def simulate_weather_conditions(
        self,
        point: GeographicPoint,
        datetime_obj: datetime,
        climate_zone: Optional[str] = None,
        scenario: str = ClimateScenario.BASELINE.value,
        synoptic_state: Optional[Dict[str, float]] = None,
    ) -> AtmosphericConditions:
        """
        Simulate physically consistent weather conditions for a specific point and time.

        Args:
            point: GeographicPoint object
            datetime_obj: Datetime for simulation
            climate_zone: Optional climate zone override
            scenario: Weather or CMIP6 climate scenario ID
            synoptic_state: Optional AR(1) synoptic perturbation dictionary for temporal coherence

        Returns:
            AtmosphericConditions object
        """
        if climate_zone is None:
            climate_zone = self.determine_climate_zone(point)
        elif climate_zone in self.climate_zones.LEGACY_MAP:
            climate_zone = self.climate_zones.LEGACY_MAP[climate_zone]

        zone_chars = self.climate_zones.ZONES[climate_zone]["characteristics"]
        scen = SCENARIO_CONFIGS.get(scenario, SCENARIO_CONFIGS[ClimateScenario.BASELINE.value])

        syn = synoptic_state
        if not syn:
            rng = np.random.default_rng(self.seed)
            syn = {
                "temp_anom": float(rng.normal(0.0, 1.5)),
                "rh_anom": float(rng.normal(0.0, 5.0)),
                "pressure_anom": float(rng.normal(0.0, 3.5)),
                "wind_anom": float(rng.normal(0.0, 0.8)),
                "storm_index": max(0.0, float(rng.normal(0.0, 0.6))),
            }
            direction_noise = float(rng.normal())
        elif "direction_n" in syn:
            # A smooth stochastic perturbation of the prevailing direction, shared
            # by the map and point forecast. The basis has unit norm everywhere,
            # so each site's marginal wind noise keeps its original variance.
            x, y = point.longitude + 120.0, point.latitude - 37.0
            direction_noise = (
                syn["direction_n"] * math.cos(y) + syn["direction_s"] * math.sin(y)
                + syn["direction_e"] * math.cos(x) + syn["direction_w"] * math.sin(x)
            ) / math.sqrt(2.0)
        else:
            direction_noise = float(np.random.default_rng(self.seed).normal())

        # Effective elevation (use DEM if elevation not explicitly provided as non-zero)
        effective_elev = (
            point.elevation
            if point.elevation != 0.0
            else self._estimate_elevation(point.latitude, point.longitude)
        )

        # 1. Seasonal daily-mean temperature (C)
        seasonal_temp = self._calculate_seasonal_temperature(
            datetime_obj, zone_chars["temperature_range"], climate_zone
        )

        # 2. Elevation lapse rate adjustment relative to zone reference elevation
        ref_elev = 1500.0 if climate_zone in ("sierra_nevada", "cascade_klamath") else 100.0
        elev_diff = effective_elev - ref_elev
        elev_temp = self.physics.calculate_temperature_at_elevation(
            seasonal_temp + 273.15, elev_diff, self.physics.constants.LAPSE_RATE_STD
        ) - 273.15

        # 3. Diurnal temperature cycle (minimum ~05:30, maximum ~14:30 local)
        diurnal_range = zone_chars["diurnal_range"]
        diurnal_temp = self._calculate_diurnal_temperature(
            datetime_obj, elev_temp, diurnal_range
        )

        # Apply synoptic anomaly & scenario temperature delta
        temperature_c = diurnal_temp + syn["temp_anom"] + scen["temp_delta_c"]

        # 4. Relative humidity (inversely coupled with diurnal temperature cycle)
        seasonal_rh = self._calculate_seasonal_humidity(
            datetime_obj, zone_chars["humidity_range"]
        )
        hour = datetime_obj.hour + datetime_obj.minute / 60.0
        # RH peaks near dawn (05:30) and bottoms in mid-afternoon (14:30)
        diurnal_rh_shift = -0.35 * (diurnal_range) * math.sin(2.0 * math.pi * (hour - 8.5) / 24.0)
        humidity = seasonal_rh + diurnal_rh_shift + syn["rh_anom"] + scen["rh_delta_pct"]

        # Apply adiabatic Foehn warming & drying if Santa Ana or Diablo wind event
        if scen.get("offshore_foehn"):
            descent_m = 650.0 if climate_zone in ("south_coast", "bay_area_central_coast") else 350.0
            temperature_c, humidity = self.physics.calculate_foehn_warming(
                temperature_c - 3.0, max(12.0, humidity), descent_m
            )

        humidity = max(4.0, min(100.0, humidity))

        # 5. Surface pressure via non-isothermal barometric equation (hPa)
        sea_level_p_pa = (1013.25 + syn["pressure_anom"] + scen["pressure_anomaly_hpa"]) * 100.0
        pressure_hpa = (
            self.physics.calculate_pressure_at_elevation(
                sea_level_p_pa, effective_elev, temperature_c + 273.15
            )
            / 100.0
        )

        # 6. Wind speed & direction
        wind_speed = self._calculate_wind_speed(
            effective_elev, climate_zone, datetime_obj, zone_chars["base_wind_ms"], syn["wind_anom"]
        )
        wind_speed = max(0.2, wind_speed * scen["wind_multiplier"])
        wind_direction = self._calculate_wind_direction(
            climate_zone, datetime_obj, scen.get("forced_wind_dir"), direction_noise
        )

        # 7. Precipitation (Mediterranean winter wet season + orographic enhancement)
        precipitation = self._calculate_precipitation(
            effective_elev,
            climate_zone,
            datetime_obj,
            humidity,
            pressure_hpa * 100.0,
            wind_speed,
            syn["storm_index"],
            scen["precip_multiplier"],
        )

        # Rain moistens the boundary layer
        if precipitation > 0.2:
            humidity = min(100.0, max(humidity, 78.0 + min(precipitation * 2.5, 20.0)))

        # 8. Cloud cover (including coastal marine layer / June Gloom)
        cloud_cover = self._calculate_cloud_cover(
            climate_zone, datetime_obj, precipitation, humidity, scen["marine_layer_boost"]
        )

        # 9. Visibility (fog/marine stratus, precipitation, elevation)
        visibility = self._calculate_visibility(
            cloud_cover, precipitation, humidity, effective_elev, climate_zone, datetime_obj
        )

        # 10. UV Index from Spencer solar geometry + cloud + elevation
        uv_index = self._calculate_uv_index(
            point.latitude, point.longitude, effective_elev, datetime_obj, cloud_cover
        )

        return AtmosphericConditions(
            temperature=round(temperature_c, 2),
            humidity=round(humidity, 2),
            pressure=round(pressure_hpa, 2),
            wind_speed=round(wind_speed, 2),
            wind_direction=round(wind_direction, 1),
            precipitation=round(precipitation, 3),
            cloud_cover=round(cloud_cover, 1),
            visibility=round(visibility, 2),
            uv_index=round(uv_index, 2),
        )

    def _calculate_seasonal_temperature(
        self,
        datetime_obj: datetime,
        temp_range: Tuple[float, float],
        climate_zone: str,
    ) -> float:
        """
        Calculate seasonal daily-mean temperature (C).
        Note: California's coast peaks in late August / September (thermal lag from Pacific Ocean).
        """
        day_of_year = datetime_obj.timetuple().tm_yday
        # Coastal zones lag peak summer by ~30 days (Indian Summer in Sept)
        phase_day = 128.0 if climate_zone in ("north_coast", "bay_area_central_coast", "south_coast") else 108.0
        seasonal_factor = math.sin(2.0 * math.pi * (day_of_year - phase_day) / 365.25)

        t_min, t_max = temp_range
        mean_temp = 0.5 * (t_min + t_max)
        amp = 0.5 * (t_max - t_min)
        return mean_temp + amp * seasonal_factor

    def _calculate_seasonal_humidity(
        self, datetime_obj: datetime, humidity_range: Tuple[float, float]
    ) -> float:
        """Calculate seasonal mean relative humidity (wet winters, dry summers)."""
        day_of_year = datetime_obj.timetuple().tm_yday
        seasonal_factor = math.cos(2.0 * math.pi * (day_of_year - 15.0) / 365.25)
        h_min, h_max = humidity_range
        return 0.5 * (h_min + h_max) + 0.5 * (h_max - h_min) * seasonal_factor

    def _calculate_diurnal_temperature(
        self, datetime_obj: datetime, base_temp: float, diurnal_range: float
    ) -> float:
        """
        Asymmetric diurnal temperature curve: minimum near 05:30, maximum near 14:30.
        """
        hour = datetime_obj.hour + datetime_obj.minute / 60.0
        amp = 0.5 * diurnal_range
        # First + small second harmonic reproduces steeper morning warming & slower evening cooling
        phase = 2.0 * math.pi * (hour - 8.5) / 24.0
        diurnal = amp * (0.90 * math.sin(phase) - 0.14 * math.sin(2.0 * phase))
        return base_temp + diurnal

    def _calculate_wind_speed(
        self,
        elevation: float,
        climate_zone: str,
        datetime_obj: datetime,
        base_wind: float,
        wind_anom: float,
    ) -> float:
        """Calculate 10 m wind speed with elevation exposure and afternoon sea/delta breeze."""
        terrain = (
            "coniferous_forest"
            if climate_zone in ("sierra_nevada", "cascade_klamath")
            else "chaparral"
        )
        elev_wind = self.physics.calculate_wind_correction_for_elevation(
            base_wind, elevation, terrain
        )

        hour = datetime_obj.hour + datetime_obj.minute / 60.0
        # Afternoon sea breeze & Delta breeze peak around 16:00 local time
        breeze_boost = 0.35 if climate_zone in (
            "bay_area_central_coast", "south_coast", "central_valley_north"
        ) else 0.25
        diurnal_factor = 1.0 + breeze_boost * math.sin(2.0 * math.pi * (hour - 10.0) / 24.0)

        return max(0.3, elev_wind * diurnal_factor + wind_anom)

    def _calculate_wind_direction(
        self,
        climate_zone: str,
        datetime_obj: datetime,
        forced_dir: Optional[float],
        direction_noise: float,
    ) -> float:
        """Calculate realistic prevailing California wind direction (degrees)."""
        if forced_dir is not None:
            return float((forced_dir + 10.0 * direction_noise) % 360.0)

        hour = datetime_obj.hour
        if climate_zone in ("north_coast", "bay_area_central_coast", "south_coast"):
            # Daytime onshore WNW sea breeze; overnight weak offshore drainage
            base = 295.0 if 9 <= hour <= 20 else 65.0
        elif climate_zone == "central_valley_north":
            # Summer afternoon Delta Breeze from SW/SSW
            base = 210.0 if 12 <= hour <= 21 else 340.0
        elif climate_zone == "central_valley_south":
            base = 315.0  # NW valley axis flow
        elif climate_zone in ("sierra_nevada", "cascade_klamath"):
            # Daytime upslope SW/W; nighttime downslope drainage ENE
            base = 240.0 if 10 <= hour <= 18 else 70.0
        else:
            base = 250.0  # Desert prevailing WSW

        return float((base + 18.0 * direction_noise) % 360.0)

    def _calculate_precipitation(
        self,
        elevation: float,
        climate_zone: str,
        datetime_obj: datetime,
        humidity: float,
        pressure_pa: float,
        wind_speed: float,
        storm_index: float,
        precip_multiplier: float,
    ) -> float:
        """
        Calculate hourly precipitation rate (mm/hr) reflecting California's
        Mediterranean wet-winter / dry-summer cycle and Sierra orographic lift.
        """
        if precip_multiplier <= 0.0:
            return 0.0

        day_of_year = datetime_obj.timetuple().tm_yday
        # Wet season peaks in Jan (day ~15), dry season bottoms in July (day ~196)
        winter_weight = 0.5 * (1.0 + math.cos(2.0 * math.pi * (day_of_year - 15.0) / 365.25))

        # Summer Sierra/Desert monsoon convection (July-Aug afternoon)
        monsoon_boost = 0.0
        if (
            climate_zone in ("sierra_nevada", "mojave_sonoran_desert")
            and 185 <= day_of_year <= 255
            and 13 <= datetime_obj.hour <= 19
        ):
            monsoon_boost = 0.25

        prob = self.physics.calculate_precipitation_probability(
            humidity / 100.0, 285.0, pressure_pa, wind_speed
        )
        effective_prob = prob * (0.10 + 0.90 * winter_weight + monsoon_boost)

        # Trigger precipitation when synoptic storm index exceeds threshold
        threshold = max(0.15, 1.35 - effective_prob * 1.4)
        if storm_index * math.sqrt(max(precip_multiplier, 0.1)) < threshold:
            return 0.0

        # Orographic enhancement: ~+45% per 1000m up to 2500m on windward slopes
        orographic_factor = 1.0 + 0.45 * min(max(elevation, 0.0) / 1000.0, 2.5)
        if climate_zone == "mojave_sonoran_desert":
            orographic_factor *= 0.35  # Rain shadow

        intensity = max(0.1, (storm_index - threshold + 0.5) * 2.2)
        return float(min(45.0, intensity * orographic_factor * precip_multiplier))

    def _calculate_cloud_cover(
        self,
        climate_zone: str,
        datetime_obj: datetime,
        precipitation: float,
        humidity: float,
        marine_layer_boost: float,
    ) -> float:
        """Calculate cloud cover (%) including coastal marine stratus."""
        base_cloud = max(0.0, (humidity - 25.0) * 1.05)

        # Coastal marine layer: overnight/morning stratus burning off by afternoon
        if climate_zone in ("north_coast", "bay_area_central_coast", "south_coast"):
            month = datetime_obj.month
            hour = datetime_obj.hour
            if month in (5, 6, 7, 8) and (hour <= 11 or hour >= 21):
                base_cloud += 28.0 + 25.0 * marine_layer_boost
            else:
                base_cloud += 15.0 * marine_layer_boost

        if precipitation > 0.0:
            base_cloud = max(base_cloud + 35.0, 82.0)

        return float(min(max(base_cloud, 0.0), 100.0))

    def _calculate_visibility(
        self,
        cloud_cover: float,
        precipitation: float,
        humidity: float,
        elevation: float,
        climate_zone: str,
        datetime_obj: datetime,
    ) -> float:
        """Calculate horizontal visibility (km), capturing coastal & Tule fog."""
        base_vis = 24.0 + min(elevation / 500.0, 6.0)

        # Coastal fog or winter Central Valley Tule fog
        if humidity >= 92.0 and (
            climate_zone in ("north_coast", "bay_area_central_coast")
            or (
                climate_zone in ("central_valley_north", "central_valley_south")
                and datetime_obj.month in (11, 12, 1, 2)
                and (datetime_obj.hour <= 10 or datetime_obj.hour >= 21)
            )
        ):
            base_vis = min(base_vis, 1.2)

        cloud_factor = 1.0 - (cloud_cover / 100.0) * 0.35
        precip_factor = 1.0 / (1.0 + 0.35 * precipitation) if precipitation > 0 else 1.0

        return float(max(0.2, min(base_vis * cloud_factor * precip_factor, 40.0)))

    def _calculate_uv_index(
        self,
        latitude: float,
        longitude: float,
        elevation: float,
        datetime_obj: datetime,
        cloud_cover: float,
    ) -> float:
        """Calculate UV Index from Spencer solar geometry, altitude, and cloud cover."""
        ghi = self.physics.calculate_solar_radiation(
            latitude, longitude, elevation, datetime_obj, cloud_cover / 100.0
        )
        if ghi <= 0.0:
            return 0.0
        # Standard erythemal irradiance scaling (~1 UV index per 92 W/m² clear-sky GHI)
        # plus ~10% UV increase per 1000 m elevation
        elev_boost = 1.0 + 0.10 * max(elevation, 0.0) / 1000.0
        uv = (ghi / 92.0) * elev_boost
        return float(max(0.0, min(uv, 14.0)))

    def synoptic_states(
        self, timestep_hours: int = 1, seed: Optional[int] = None
    ) -> Iterator[Dict[str, float]]:
        """Yield the same regional weather sequence regardless of grid or scenario."""
        seed = seed if seed is not None else self.seed
        rng = np.random.default_rng(seed)
        # Keep wind-direction draws independent of the original AR(1) stream.
        wind_rng = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(1,)))
        directions = wind_rng.normal(size=4)
        # Initialize AR(1) synoptic state (persistence phi = 0.92 per hour)
        phi = 0.92 ** timestep_hours
        innov_scale = math.sqrt(max(0.01, 1.0 - phi ** 2))
        syn = {
            "temp_anom": float(rng.normal(0.0, 1.5)),
            "rh_anom": float(rng.normal(0.0, 5.0)),
            "pressure_anom": float(rng.normal(0.0, 3.0)),
            "wind_anom": float(rng.normal(0.0, 0.7)),
            "storm_index": max(0.0, float(rng.normal(0.2, 0.5))),
        }

        while True:
            yield {
                **syn,
                "direction_n": directions[0], "direction_s": directions[1],
                "direction_e": directions[2], "direction_w": directions[3],
            }
            directions = phi * directions + innov_scale * wind_rng.normal(size=4)
            # Evolve synoptic state smoothly via AR(1)
            syn = {
                "temp_anom": phi * syn["temp_anom"] + innov_scale * float(rng.normal(0.0, 1.5)),
                "rh_anom": phi * syn["rh_anom"] + innov_scale * float(rng.normal(0.0, 5.0)),
                "pressure_anom": phi * syn["pressure_anom"] + innov_scale * float(rng.normal(0.0, 3.0)),
                "wind_anom": phi * syn["wind_anom"] + innov_scale * float(rng.normal(0.0, 0.7)),
                "storm_index": max(
                    0.0, phi * syn["storm_index"] + innov_scale * float(rng.normal(0.2, 0.55))
                ),
            }

    def generate_weather_forecast(
        self,
        point: GeographicPoint,
        start_time: datetime,
        duration_hours: int = 24,
        timestep_hours: int = 1,
        scenario: str = ClimateScenario.BASELINE.value,
        seed: Optional[int] = None,
    ) -> WeatherForecast:
        """
        Generate a temporally coherent weather forecast using an AR(1) synoptic
        perturbation process so weather evolves realistically hour by hour.
        """
        climate_zone = self.determine_climate_zone(point)
        states = self.synoptic_states(timestep_hours, seed)
        end_time = forecast_hour(start_time, duration_hours)
        conditions = [
            self.simulate_weather_conditions(
                point, forecast_hour(start_time, hour),
                climate_zone=climate_zone, scenario=scenario, synoptic_state=next(states),
            )
            for hour in range(0, duration_hours + 1, timestep_hours)
        ]
        return WeatherForecast(
            location=point,
            start_time=start_time,
            end_time=end_time,
            timestep=timedelta(hours=timestep_hours),
            conditions=conditions,
            climate_zone=climate_zone,
            scenario=scenario,
        )

    def get_point_diagnostics(
        self,
        point: GeographicPoint,
        datetime_obj: datetime,
        scenario: str = ClimateScenario.BASELINE.value,
        synoptic_state: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Compute a complete atmospheric physics diagnostic snapshot for a location
        (surface weather + radiation + VPD + LCL + theta/theta_e + wet-bulb + ET0 + heat flux + topography).
        """
        elev = (
            point.elevation
            if point.elevation != 0.0
            else self._estimate_elevation(point.latitude, point.longitude)
        )
        pt = GeographicPoint(point.latitude, point.longitude, elev)
        zone = self.determine_climate_zone(pt)
        slope, aspect = self.geography.calculate_slope_and_aspect(pt)
        veg = self.geography.determine_vegetation_type(pt)
        cond = self.simulate_weather_conditions(pt, datetime_obj, zone, scenario, synoptic_state)

        t_k = cond.temperature + 273.15
        rh_frac = cond.humidity / 100.0
        p_pa = cond.pressure * 100.0
        td_k = cond.dew_point + 273.15

        solar_pos = self.physics.calculate_solar_position(pt.latitude, pt.longitude, datetime_obj)
        ghi = self.physics.calculate_solar_radiation(
            pt.latitude, pt.longitude, elev, datetime_obj, cond.cloud_cover / 100.0
        )
        et0 = self.physics.calculate_evapotranspiration(
            t_k, rh_frac, cond.wind_speed, ghi, veg, p_pa
        )
        flux = self.physics.calculate_heat_flux(t_k, rh_frac, cond.wind_speed, ghi, p_pa)
        stability = self.physics.calculate_atmospheric_stability(
            t_k, -self.physics.constants.LAPSE_RATE_STD, cond.wind_speed, ghi
        )

        return {
            "location": {
                "latitude": pt.latitude,
                "longitude": pt.longitude,
                "elevation_m": round(elev, 1),
                "slope_deg": slope,
                "aspect_deg": aspect,
                "in_california": self.geography.is_in_california(pt.latitude, pt.longitude),
                "climate_zone": zone,
                "climate_zone_name": self.climate_zones.ZONES[zone]["name"],
                "vegetation_type": veg,
            },
            "timestamp": datetime_obj.isoformat(),
            "scenario": scenario,
            "conditions": {
                "temperature_c": cond.temperature,
                "humidity_pct": cond.humidity,
                "pressure_hpa": cond.pressure,
                "wind_speed_ms": cond.wind_speed,
                "wind_direction_deg": cond.wind_direction,
                "precipitation_mm_hr": cond.precipitation,
                "cloud_cover_pct": cond.cloud_cover,
                "visibility_km": cond.visibility,
                "uv_index": cond.uv_index,
                "dew_point_c": round(cond.dew_point, 2),
                "heat_index_c": round(cond.heat_index, 2),
                "wind_chill_c": round(cond.wind_chill, 2),
                "weather_condition": cond.weather_condition.value,
            },
            "thermodynamics": {
                "vpd_kpa": round(cond.vpd_kpa, 3),
                "wet_bulb_c": round(
                    self.physics.calculate_wet_bulb_temperature(cond.temperature, cond.humidity), 2
                ),
                "potential_temperature_k": round(
                    self.physics.calculate_potential_temperature(t_k, p_pa), 2
                ),
                "equivalent_potential_temperature_k": round(
                    self.physics.calculate_equivalent_potential_temperature(t_k, rh_frac, p_pa), 2
                ),
                "lcl_height_m": round(self.physics.calculate_lcl_height(t_k, td_k), 1),
                "air_density_kg_m3": round(
                    self.physics.calculate_air_density(t_k, p_pa, rh_frac), 4
                ),
                "mixing_ratio_g_kg": round(
                    self.physics.calculate_mixing_ratio(t_k, rh_frac, p_pa) * 1000.0, 3
                ),
                "pasquill_stability_class": stability,
            },
            "radiation_and_energy": {
                "solar_elevation_deg": round(solar_pos["elevation_deg"], 2),
                "solar_radiation_wm2": round(ghi, 1),
                "evapotranspiration_mm_hr": round(et0, 4),
                "net_radiation_wm2": round(flux["net_radiation"], 1),
                "sensible_heat_wm2": round(flux["sensible_heat"], 1),
                "latent_heat_wm2": round(flux["latent_heat"], 1),
                "ground_heat_wm2": round(flux["ground_heat"], 1),
            },
        }

    def run_climate_simulation(
        self,
        simulation_id: str,
        start_time: datetime,
        duration_days: int = 7,
        grid_resolution: float = 0.25,
        scenario: str = ClimateScenario.BASELINE.value,
    ) -> ClimateSimulation:
        """
        Run a complete spatial climate simulation across California.
        """
        import time

        t0 = time.perf_counter()
        self.logger.log_simulation_start(
            simulation_id,
            {
                "start_time": start_time.isoformat(),
                "duration_days": duration_days,
                "grid_resolution": grid_resolution,
                "scenario": scenario,
            },
        )

        grid = self.create_california_grid(grid_resolution, mask_to_state=True)
        step = max(1, len(grid.points) // 40)

        weather_forecasts: List[WeatherForecast] = []
        for idx, point in enumerate(grid.points[::step]):
            forecast = self.generate_weather_forecast(
                point,
                start_time,
                duration_days * 24,
                timestep_hours=6,
                scenario=scenario,
                seed=(self.seed + idx) if self.seed is not None else None,
            )
            weather_forecasts.append(forecast)

        elapsed = round(time.perf_counter() - t0, 3)

        simulation = ClimateSimulation(
            simulation_id=simulation_id,
            start_time=start_time,
            end_time=forecast_hour(start_time, duration_days * 24),
            grid=grid,
            weather_forecasts=weather_forecasts,
            fire_risk_assessments=[],
            metadata={
                "grid_resolution": grid_resolution,
                "scenario": scenario,
                "total_points": len(grid.points),
                "forecast_points": len(weather_forecasts),
                "duration_seconds": elapsed,
            },
        )

        self.logger.log_simulation_complete(
            simulation_id,
            elapsed,
            {
                "total_forecasts": len(weather_forecasts),
                "grid_points": len(grid.points),
            },
        )

        return simulation
