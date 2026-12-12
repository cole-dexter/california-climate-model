"""
Core data models for California climate simulation and wildfire risk assessment.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
import math
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator


class WeatherCondition(str, Enum):
    """Weather condition classifications."""

    CLEAR = "clear"
    PARTLY_CLOUDY = "partly_cloudy"
    CLOUDY = "cloudy"
    RAIN = "rain"
    HEAVY_RAIN = "heavy_rain"
    SNOW = "snow"
    STORM = "storm"
    FOG = "fog"
    WIND = "wind"
    EXTREME_HEAT = "extreme_heat"


class FireRiskLevel(str, Enum):
    """Wildfire danger rating levels."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"
    EXTREME = "extreme"


class SuppressionDifficulty(str, Enum):
    """Fire suppression difficulty based on Byram flame length (NWCG)."""

    DIRECT_HAND_CREW = "direct_hand_crew"          # Flame length < 1.2 m (4 ft)
    EQUIPMENT_DOZERS = "equipment_dozers"          # 1.2 - 2.4 m (4 - 8 ft)
    CONTROL_PROBLEMS = "control_problems"          # 2.4 - 3.4 m (8 - 11 ft), torching/spotting
    EXTREME_CROWNING = "extreme_crowning"          # > 3.4 m (> 11 ft), crowning & long-range spotting


class ClimateScenario(str, Enum):
    """Supported synoptic weather & CMIP6 climate projection scenarios."""

    BASELINE = "baseline"
    SANTA_ANA = "santa_ana"
    DIABLO_WIND = "diablo_wind"
    ATMOSPHERIC_RIVER = "atmospheric_river"
    HEAT_DOME = "heat_dome"
    MARINE_LAYER = "marine_layer"
    SSP2_45_2050 = "ssp2_45_2050"
    SSP5_85_2050 = "ssp5_85_2050"
    SSP5_85_2100 = "ssp5_85_2100"


@dataclass
class GeographicPoint:
    """Represents a geographic coordinate with elevation."""

    latitude: float
    longitude: float
    elevation: float = 0.0

    def __post_init__(self) -> None:
        if not (-90.0 <= self.latitude <= 90.0):
            raise ValueError("Latitude must be between -90 and 90 degrees")
        if not (-180.0 <= self.longitude <= 180.0):
            raise ValueError("Longitude must be between -180 and 180 degrees")


@dataclass
class AtmosphericConditions:
    """Atmospheric conditions at a specific geographic point and time."""

    temperature: float       # Celsius
    humidity: float          # Relative humidity percentage (0-100)
    pressure: float          # hPa
    wind_speed: float        # m/s (10 m height)
    wind_direction: float    # Meteorological degrees (0-360, direction wind comes FROM)
    precipitation: float     # mm/hour
    cloud_cover: float       # Percentage (0-100)
    visibility: float        # km
    uv_index: float          # 0-14+

    # Derived thermodynamic and comfort properties
    dew_point: float = field(init=False)
    heat_index: float = field(init=False)
    wind_chill: float = field(init=False)
    vpd_kpa: float = field(init=False)
    weather_condition: WeatherCondition = field(init=False)

    def __post_init__(self) -> None:
        self.humidity = max(0.5, min(100.0, float(self.humidity)))
        self.cloud_cover = max(0.0, min(100.0, float(self.cloud_cover)))
        self.wind_speed = max(0.0, float(self.wind_speed))
        self.wind_direction = float(self.wind_direction) % 360.0
        self.precipitation = max(0.0, float(self.precipitation))
        self.visibility = max(0.05, float(self.visibility))
        self.uv_index = max(0.0, float(self.uv_index))

        self.dew_point = self._calculate_dew_point()
        self.vpd_kpa = self._calculate_vpd_kpa()
        self.heat_index = self._calculate_heat_index()
        self.wind_chill = self._calculate_wind_chill()
        self.weather_condition = self._classify_condition()

    def _calculate_dew_point(self) -> float:
        """Calculate dew point temperature (Celsius) via Bolton (1980) Magnus formula."""
        a = 17.625
        b = 243.04
        rh_frac = max(self.humidity / 100.0, 1e-4)
        alpha = math.log(rh_frac) + (a * self.temperature) / (b + self.temperature)
        return (b * alpha) / (a - alpha)

    def _calculate_vpd_kpa(self) -> float:
        """Calculate Vapor Pressure Deficit (kPa) using Tetens/Bolton saturation pressure."""
        es = 0.61078 * math.exp((17.27 * self.temperature) / (self.temperature + 237.3))
        ea = es * (self.humidity / 100.0)
        return max(0.0, es - ea)

    def _calculate_heat_index(self) -> float:
        """
        Calculate NWS Rothfusz (1990) Heat Index (Celsius) with Steadman adjustments.
        """
        t_f = self.temperature * 9.0 / 5.0 + 32.0
        rh = self.humidity

        # Steadman's simple formula first
        simple_hi = 0.5 * (t_f + 61.0 + ((t_f - 68.0) * 1.2) + (rh * 0.094))
        if (simple_hi + t_f) / 2.0 < 80.0:
            hi_f = simple_hi
        else:
            hi_f = (
                -42.379
                + 2.04901523 * t_f
                + 10.14333127 * rh
                - 0.22475541 * t_f * rh
                - 0.00683783 * (t_f ** 2)
                - 0.05481717 * (rh ** 2)
                + 0.00122874 * (t_f ** 2) * rh
                + 0.00085282 * t_f * (rh ** 2)
                - 0.00000199 * (t_f ** 2) * (rh ** 2)
            )
            if rh < 13.0 and 80.0 <= t_f <= 112.0:
                hi_f -= ((13.0 - rh) / 4.0) * math.sqrt((17.0 - abs(t_f - 95.0)) / 17.0)
            elif rh > 85.0 and 80.0 <= t_f <= 87.0:
                hi_f += ((rh - 85.0) / 10.0) * ((87.0 - t_f) / 5.0)

        hi_c = (hi_f - 32.0) * 5.0 / 9.0
        return max(hi_c, self.temperature) if self.temperature >= 26.7 else self.temperature

    def _calculate_wind_chill(self) -> float:
        """
        Calculate Environment Canada / NWS Wind Chill (Celsius).
        Valid for T <= 10 C and wind speed >= 4.8 km/h (1.33 m/s).
        """
        wind_kmh = self.wind_speed * 3.6
        if self.temperature > 10.0 or wind_kmh < 4.8:
            return self.temperature

        v016 = wind_kmh ** 0.16
        wc = 13.12 + 0.6215 * self.temperature - 11.37 * v016 + 0.3965 * self.temperature * v016
        return min(wc, self.temperature)

    def _classify_condition(self) -> WeatherCondition:
        """Classify predominant surface weather condition."""
        if self.precipitation >= 0.2:
            if self.temperature <= 1.0:
                return WeatherCondition.SNOW
            if self.precipitation >= 7.5 and self.wind_speed >= 12.0:
                return WeatherCondition.STORM
            if self.precipitation >= 5.0:
                return WeatherCondition.HEAVY_RAIN
            return WeatherCondition.RAIN
        if self.visibility < 1.5 and self.humidity >= 85.0:
            return WeatherCondition.FOG
        if self.wind_speed >= 13.5:
            return WeatherCondition.WIND
        if self.temperature >= 38.0:
            return WeatherCondition.EXTREME_HEAT
        if self.cloud_cover >= 75.0:
            return WeatherCondition.CLOUDY
        if self.cloud_cover >= 30.0:
            return WeatherCondition.PARTLY_CLOUDY
        return WeatherCondition.CLEAR


@dataclass
class FireWeatherIndices:
    """Standard fire weather indices (Canadian FWI, Fosberg FFWI, HDW, Red Flag)."""

    ffmc: float               # Fine Fuel Moisture Code (0-101)
    dmc: float                # Duff Moisture Code (0-300+)
    dc: float                 # Drought Code (0-1000+)
    isi: float                # Initial Spread Index
    bui: float                # Buildup Index
    fwi: float                # Canadian Fire Weather Index
    dsr: float                # Daily Severity Rating
    fosberg_ffwi: float       # Fosberg Fire Weather Index (0-100)
    hdw_index: float          # Hot-Dry-Windy Index (Srock et al. 2018)
    vpd_kpa: float            # Vapor Pressure Deficit (kPa)
    red_flag_warning: bool    # Modeled critical fire weather, independent of issued NWS alerts


@dataclass
class FireRiskFactors:
    """Factors contributing to wildfire risk."""

    temperature: float
    humidity: float
    wind_speed: float
    precipitation: float
    fuel_moisture: float        # Fine dead fuel moisture (%)
    vegetation_density: float   # 0-1 scale
    slope_angle: float          # degrees
    aspect: float               # degrees (0-360)
    elevation: float            # meters
    drought_index: float        # 0-1 scale

    def calculate_risk_score(self) -> float:
        """Calculate physics-weighted fire risk score (0-1)."""
        weights = {
            "temperature": 0.14,
            "humidity": 0.18,
            "wind_speed": 0.18,
            "precipitation": 0.08,
            "fuel_moisture": 0.17,
            "vegetation_density": 0.08,
            "slope_angle": 0.07,
            "drought_index": 0.10,
        }

        temp_score = min(max((self.temperature - 5.0) / 38.0, 0.0), 1.0)
        humidity_score = max(0.0, min(1.0, (1.0 - self.humidity / 100.0) ** 1.15))
        wind_score = min(self.wind_speed / 22.0, 1.0)
        precip_score = 1.0 - min(self.precipitation / 5.0, 1.0)
        # Fine dead fuel moisture < 5% is critical; > 25% is near moisture of extinction
        fuel_score = max(0.0, min(1.0, 1.0 - (self.fuel_moisture - 2.0) / 28.0))
        veg_score = max(0.0, min(1.0, self.vegetation_density))
        slope_score = min(self.slope_angle / 40.0, 1.0)
        drought_score = max(0.0, min(1.0, self.drought_index))

        # South/southwest-facing slopes dry faster in Northern Hemisphere
        aspect_rad = math.radians(self.aspect - 202.5)
        aspect_boost = 0.03 * max(0.0, math.cos(aspect_rad))

        risk_score = (
            weights["temperature"] * temp_score
            + weights["humidity"] * humidity_score
            + weights["wind_speed"] * wind_score
            + weights["precipitation"] * precip_score
            + weights["fuel_moisture"] * fuel_score
            + weights["vegetation_density"] * veg_score
            + weights["slope_angle"] * slope_score
            + weights["drought_index"] * drought_score
            + aspect_boost
        )

        # Active heavy rainfall strongly suppresses fire risk
        if self.precipitation >= 2.5:
            risk_score *= max(0.15, 1.0 - self.precipitation / 12.0)

        return min(max(risk_score, 0.0), 1.0)

    def get_risk_level(self) -> FireRiskLevel:
        """Classify fire risk level from calculated score."""
        score = self.calculate_risk_score()
        return score_to_risk_level(score)


def score_to_risk_level(score: float) -> FireRiskLevel:
    """Convert a normalized 0-1 fire risk score to a FireRiskLevel."""
    if score < 0.22:
        return FireRiskLevel.LOW
    if score < 0.42:
        return FireRiskLevel.MODERATE
    if score < 0.62:
        return FireRiskLevel.HIGH
    if score < 0.80:
        return FireRiskLevel.VERY_HIGH
    return FireRiskLevel.EXTREME


class ClimateGrid(BaseModel):
    """Represents a spatial grid of climate data points."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    points: List[GeographicPoint] = Field(description="Grid points")
    resolution: float = Field(description="Grid resolution in degrees")
    bounds: Dict[str, float] = Field(description="Grid boundaries")

    @field_validator("bounds")
    @classmethod
    def validate_bounds(cls, v: Dict[str, float]) -> Dict[str, float]:
        required_keys = ["north", "south", "east", "west"]
        if not all(key in v for key in required_keys):
            raise ValueError("Bounds must contain north, south, east, west")
        if v["north"] <= v["south"] or v["east"] <= v["west"]:
            raise ValueError("Invalid bounds values: north > south and east > west required")
        return v


class WeatherForecast(BaseModel):
    """Weather forecast for a specific location and time period."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    location: GeographicPoint
    start_time: datetime
    end_time: datetime
    timestep: timedelta
    conditions: List[AtmosphericConditions] = Field(description="Forecast conditions")
    climate_zone: Optional[str] = Field(default=None, description="California climate zone")
    scenario: str = Field(default="baseline", description="Active climate/weather scenario")

    @model_validator(mode="after")
    def validate_conditions_length(self) -> "WeatherForecast":
        start, end = self.start_time, self.end_time
        if start.tzinfo and end.tzinfo:
            start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        expected_length = int((end - start) / self.timestep) + 1
        if len(self.conditions) != expected_length:
            raise ValueError(f"Expected {expected_length} conditions, got {len(self.conditions)}")
        return self


class FireRiskAssessment(BaseModel):
    """Fire risk assessment for a specific location."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    location: GeographicPoint
    assessment_time: datetime
    risk_factors: FireRiskFactors
    risk_level: FireRiskLevel
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0, description="Assessment confidence")
    recommendations: List[str] = Field(default_factory=list)
    vegetation_type: str = Field(default="chaparral", description="Mapped vegetation / fuel type")
    fire_indices: Optional[FireWeatherIndices] = Field(default=None, description="FWI / FFWI / HDW indices")
    ml_risk_score: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="ML ensemble risk prediction")


class ClimateSimulation(BaseModel):
    """Complete climate simulation result."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    simulation_id: str
    start_time: datetime
    end_time: datetime
    grid: ClimateGrid
    weather_forecasts: List[WeatherForecast]
    fire_risk_assessments: List[FireRiskAssessment]
    metadata: Dict[str, Any] = Field(default_factory=dict)
