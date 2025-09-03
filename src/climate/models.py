"""
Core data models for climate simulation.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
from enum import Enum
import numpy as np
from pydantic import BaseModel, Field, validator


class WeatherCondition(str, Enum):
    """Weather condition types."""
    CLEAR = "clear"
    PARTLY_CLOUDY = "partly_cloudy"
    CLOUDY = "cloudy"
    RAIN = "rain"
    STORM = "storm"
    FOG = "fog"
    WIND = "wind"


class FireRiskLevel(str, Enum):
    """Fire risk levels."""
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"
    EXTREME = "extreme"


@dataclass
class GeographicPoint:
    """Represents a geographic coordinate."""
    latitude: float
    longitude: float
    elevation: float = 0.0
    
    def __post_init__(self):
        """Validate coordinates."""
        if not (-90 <= self.latitude <= 90):
            raise ValueError("Latitude must be between -90 and 90 degrees")
        if not (-180 <= self.longitude <= 180):
            raise ValueError("Longitude must be between -180 and 180 degrees")


@dataclass
class AtmosphericConditions:
    """Atmospheric conditions at a specific point and time."""
    temperature: float  # Celsius
    humidity: float  # Percentage (0-100)
    pressure: float  # hPa
    wind_speed: float  # m/s
    wind_direction: float  # degrees (0-360)
    precipitation: float  # mm/hour
    cloud_cover: float  # Percentage (0-100)
    visibility: float  # km
    uv_index: float  # 0-11+
    
    # Derived atmospheric properties
    dew_point: float = field(init=False)
    heat_index: float = field(init=False)
    wind_chill: float = field(init=False)
    
    def __post_init__(self):
        """Calculate derived atmospheric properties."""
        self.dew_point = self._calculate_dew_point()
        self.heat_index = self._calculate_heat_index()
        self.wind_chill = self._calculate_wind_chill()
    
    def _calculate_dew_point(self) -> float:
        """Calculate dew point temperature."""
        # Magnus formula
        a = 17.27
        b = 237.7
        alpha = ((a * self.temperature) / (b + self.temperature)) + np.log(self.humidity / 100.0)
        return (b * alpha) / (a - alpha)
    
    def _calculate_heat_index(self) -> float:
        """Calculate heat index (feels like temperature)."""
        if self.temperature < 27:
            return self.temperature
        
        # Simplified heat index calculation
        hi = -8.78469475556 + 1.61139411 * self.temperature + 2.33854883889 * self.humidity
        hi += -0.14611605 * self.temperature * self.humidity
        hi += -0.012308094 * (self.temperature ** 2)
        hi += -0.0164248277778 * (self.humidity ** 2)
        hi += 0.002211732 * (self.temperature ** 2) * self.humidity
        hi += 0.00072546 * self.temperature * (self.humidity ** 2)
        hi += -0.000003582 * (self.temperature ** 2) * (self.humidity ** 2)
        
        return max(hi, self.temperature)
    
    def _calculate_wind_chill(self) -> float:
        """Calculate wind chill temperature."""
        if self.temperature > 10 or self.wind_speed < 4.8:
            return self.temperature
        
        # Wind chill formula
        wc = 13.12 + 0.6215 * self.temperature - 11.37 * (self.wind_speed ** 0.16)
        wc += 0.3965 * self.temperature * (self.wind_speed ** 0.16)
        
        return wc


@dataclass
class FireRiskFactors:
    """Factors contributing to wildfire risk."""
    temperature: float
    humidity: float
    wind_speed: float
    precipitation: float
    fuel_moisture: float  # Percentage
    vegetation_density: float  # 0-1 scale
    slope_angle: float  # degrees
    aspect: float  # degrees (0-360)
    elevation: float  # meters
    drought_index: float  # 0-1 scale
    
    def calculate_risk_score(self) -> float:
        """Calculate overall fire risk score (0-1)."""
        # Weighted combination of factors
        weights = {
            'temperature': 0.15,
            'humidity': 0.20,
            'wind_speed': 0.15,
            'precipitation': 0.10,
            'fuel_moisture': 0.15,
            'vegetation_density': 0.10,
            'slope_angle': 0.05,
            'drought_index': 0.10
        }
        
        # Normalize factors to 0-1 scale
        temp_score = min(self.temperature / 40.0, 1.0)  # 40°C = max
        humidity_score = 1.0 - (self.humidity / 100.0)  # Lower humidity = higher risk
        wind_score = min(self.wind_speed / 20.0, 1.0)  # 20 m/s = max
        precip_score = 1.0 - min(self.precipitation / 10.0, 1.0)  # No rain = higher risk
        fuel_score = 1.0 - (self.fuel_moisture / 100.0)  # Lower moisture = higher risk
        veg_score = self.vegetation_density
        slope_score = min(self.slope_angle / 45.0, 1.0)  # 45° = max
        drought_score = self.drought_index
        
        # Calculate weighted score
        risk_score = (
            weights['temperature'] * temp_score +
            weights['humidity'] * humidity_score +
            weights['wind_speed'] * wind_score +
            weights['precipitation'] * precip_score +
            weights['fuel_moisture'] * fuel_score +
            weights['vegetation_density'] * veg_score +
            weights['slope_angle'] * slope_score +
            weights['drought_index'] * drought_score
        )
        
        return min(max(risk_score, 0.0), 1.0)
    
    def get_risk_level(self) -> FireRiskLevel:
        """Get fire risk level based on calculated score."""
        score = self.calculate_risk_score()
        if score < 0.2:
            return FireRiskLevel.LOW
        elif score < 0.4:
            return FireRiskLevel.MODERATE
        elif score < 0.6:
            return FireRiskLevel.HIGH
        elif score < 0.8:
            return FireRiskLevel.VERY_HIGH
        else:
            return FireRiskLevel.EXTREME


class ClimateGrid(BaseModel):
    """Represents a grid of climate data points."""
    points: List[GeographicPoint] = Field(description="Grid points")
    resolution: float = Field(description="Grid resolution in degrees")
    bounds: Dict[str, float] = Field(description="Grid boundaries")
    
    @validator('bounds')
    def validate_bounds(cls, v):
        """Validate grid bounds."""
        required_keys = ['north', 'south', 'east', 'west']
        if not all(key in v for key in required_keys):
            raise ValueError("Bounds must contain north, south, east, west")
        if v['north'] <= v['south'] or v['east'] <= v['west']:
            raise ValueError("Invalid bounds values")
        return v


class WeatherForecast(BaseModel):
    """Weather forecast for a specific location and time period."""
    location: GeographicPoint
    start_time: datetime
    end_time: datetime
    timestep: timedelta
    conditions: List[AtmosphericConditions] = Field(description="Forecast conditions")
    
    @validator('conditions')
    def validate_conditions_length(cls, v, values):
        """Validate that conditions match the time period."""
        if 'start_time' in values and 'end_time' in values and 'timestep' in values:
            expected_length = int((values['end_time'] - values['start_time']) / values['timestep']) + 1
            if len(v) != expected_length:
                raise ValueError(f"Expected {expected_length} conditions, got {len(v)}")
        return v


class FireRiskAssessment(BaseModel):
    """Fire risk assessment for a specific location."""
    location: GeographicPoint
    assessment_time: datetime
    risk_factors: FireRiskFactors
    risk_level: FireRiskLevel
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0, description="Assessment confidence")
    recommendations: List[str] = Field(default_factory=list)


class ClimateSimulation(BaseModel):
    """Complete climate simulation result."""
    simulation_id: str
    start_time: datetime
    end_time: datetime
    grid: ClimateGrid
    weather_forecasts: List[WeatherForecast]
    fire_risk_assessments: List[FireRiskAssessment]
    metadata: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat(),
            timedelta: lambda v: v.total_seconds()
        }
