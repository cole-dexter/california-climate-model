"""
Wildfire risk assessment engine for California climate model.
"""

import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict, Any, Tuple, Optional
from dataclasses import dataclass
import xarray as xr
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
import joblib

from ..climate.models import (
    GeographicPoint, AtmosphericConditions, FireRiskFactors, 
    FireRiskLevel, FireRiskAssessment, ClimateSimulation
)
from ..utils.logging import ClimateModelLogger


@dataclass
class VegetationType:
    """Vegetation type characteristics for fire risk assessment."""
    name: str
    fuel_load: float  # kg/m²
    moisture_content: float  # Percentage
    flammability: float  # 0-1 scale
    spread_rate: float  # m/s
    heat_content: float  # MJ/kg


class CaliforniaVegetationTypes:
    """California vegetation type definitions."""
    VEGETATION_TYPES = {
        "chaparral": VegetationType(
            name="chaparral",
            fuel_load=8.0,
            moisture_content=15.0,
            flammability=0.9,
            spread_rate=0.5,
            heat_content=18.0
        ),
        "oak_woodland": VegetationType(
            name="oak_woodland",
            fuel_load=12.0,
            moisture_content=25.0,
            flammability=0.6,
            spread_rate=0.3,
            heat_content=16.0
        ),
        "coniferous_forest": VegetationType(
            name="coniferous_forest",
            fuel_load=20.0,
            moisture_content=20.0,
            flammability=0.8,
            spread_rate=0.4,
            heat_content=19.0
        ),
        "grassland": VegetationType(
            name="grassland",
            fuel_load=3.0,
            moisture_content=10.0,
            flammability=0.7,
            spread_rate=0.8,
            heat_content=17.0
        ),
        "desert_shrub": VegetationType(
            name="desert_shrub",
            fuel_load=2.0,
            moisture_content=5.0,
            flammability=0.5,
            spread_rate=0.2,
            heat_content=15.0
        ),
        "agricultural": VegetationType(
            name="agricultural",
            fuel_load=1.0,
            moisture_content=30.0,
            flammability=0.3,
            spread_rate=0.1,
            heat_content=14.0
        )
    }


class FireRiskEngine:
    """Main fire risk assessment engine."""
    
    def __init__(self):
        self.logger = ClimateModelLogger("fire_risk_engine")
        self.vegetation_types = CaliforniaVegetationTypes()
        self.ml_model = None
        self.scaler = StandardScaler()
        self._initialize_ml_model()
    
    def _initialize_ml_model(self):
        """Initialize machine learning model for fire risk prediction."""
        # In a real implementation, this would load a pre-trained model
        # For now, we'll create a simple Random Forest model
        self.ml_model = RandomForestRegressor(
            n_estimators=100,
            max_depth=10,
            random_state=42
        )
        
        # Generate synthetic training data for demonstration
        self._generate_training_data()
    
    def _generate_training_data(self):
        """Generate synthetic training data for the ML model."""
        np.random.seed(42)
        n_samples = 1000
        
        # Generate synthetic features
        X = np.random.rand(n_samples, 10)  # 10 features
        y = np.random.rand(n_samples)  # Target risk scores
        
        # Fit the model
        X_scaled = self.scaler.fit_transform(X)
        self.ml_model.fit(X_scaled, y)
    
    def determine_vegetation_type(self, point: GeographicPoint) -> str:
        """
        Determine vegetation type for a given geographic point.
        
        Args:
            point: GeographicPoint object
            
        Returns:
            Vegetation type name
        """
        # Simplified vegetation mapping based on California geography
        if point.elevation > 1500:  # High elevation - coniferous forest
            return "coniferous_forest"
        elif point.latitude > 40.0 and point.longitude < -120.0:  # Northern coastal
            return "oak_woodland"
        elif point.longitude < -120.0:  # Coastal areas
            return "chaparral"
        elif point.longitude > -118.0:  # Desert areas
            return "desert_shrub"
        elif 35.0 <= point.latitude <= 40.0 and -122.0 <= point.longitude <= -118.0:  # Central Valley
            return "agricultural"
        else:
            return "grassland"
    
    def calculate_fuel_moisture(self, point: GeographicPoint, 
                              conditions: AtmosphericConditions,
                              vegetation_type: str,
                              days_since_rain: int = 0) -> float:
        """
        Calculate fuel moisture content based on environmental conditions.
        
        Args:
            point: GeographicPoint object
            conditions: AtmosphericConditions object
            vegetation_type: Type of vegetation
            days_since_rain: Days since last significant rainfall
            
        Returns:
            Fuel moisture content (percentage)
        """
        veg_type = self.vegetation_types.VEGETATION_TYPES[vegetation_type]
        base_moisture = veg_type.moisture_content
        
        # Temperature effect (higher temp = lower moisture)
        temp_factor = 1.0 - (conditions.temperature - 20.0) / 50.0
        temp_factor = max(0.1, min(1.0, temp_factor))
        
        # Humidity effect
        humidity_factor = conditions.humidity / 100.0
        
        # Wind effect (higher wind = lower moisture)
        wind_factor = 1.0 - (conditions.wind_speed / 20.0) * 0.3
        wind_factor = max(0.1, min(1.0, wind_factor))
        
        # Days since rain effect
        rain_factor = max(0.1, 1.0 - (days_since_rain / 30.0))
        
        # Solar radiation effect (simplified)
        solar_factor = 1.0 - (conditions.uv_index / 11.0) * 0.2
        solar_factor = max(0.1, min(1.0, solar_factor))
        
        # Calculate final moisture content
        moisture = base_moisture * temp_factor * humidity_factor * wind_factor * rain_factor * solar_factor
        
        return max(min(moisture, 100.0), 1.0)
    
    def calculate_drought_index(self, point: GeographicPoint,
                              conditions: AtmosphericConditions,
                              days_since_rain: int,
                              seasonal_precipitation: float = 0.0) -> float:
        """
        Calculate drought index (0-1, where 1 is extreme drought).
        
        Args:
            point: GeographicPoint object
            conditions: AtmosphericConditions object
            days_since_rain: Days since last significant rainfall
            seasonal_precipitation: Seasonal precipitation total (mm)
            
        Returns:
            Drought index (0-1)
        """
        # Base drought from days since rain
        rain_drought = min(days_since_rain / 60.0, 1.0)  # 60 days = max drought
        
        # Temperature effect (higher temp = more drought)
        temp_drought = (conditions.temperature - 15.0) / 30.0
        temp_drought = max(0.0, min(1.0, temp_drought))
        
        # Humidity effect (lower humidity = more drought)
        humidity_drought = 1.0 - (conditions.humidity / 100.0)
        
        # Seasonal precipitation effect
        expected_precip = 300.0  # mm (simplified)
        precip_drought = max(0.0, 1.0 - (seasonal_precipitation / expected_precip))
        
        # Weighted combination
        drought_index = (
            0.4 * rain_drought +
            0.3 * temp_drought +
            0.2 * humidity_drought +
            0.1 * precip_drought
        )
        
        return max(min(drought_index, 1.0), 0.0)
    
    def calculate_vegetation_density(self, point: GeographicPoint,
                                   vegetation_type: str,
                                   seasonal_growth: float = 1.0) -> float:
        """
        Calculate vegetation density (0-1 scale).
        
        Args:
            point: GeographicPoint object
            vegetation_type: Type of vegetation
            seasonal_growth: Seasonal growth factor (0-2)
            
        Returns:
            Vegetation density (0-1)
        """
        veg_type = self.vegetation_types.VEGETATION_TYPES[vegetation_type]
        
        # Base density from fuel load
        base_density = min(veg_type.fuel_load / 20.0, 1.0)
        
        # Elevation effect (higher elevation = lower density in some areas)
        elevation_factor = 1.0 - (point.elevation / 3000.0) * 0.3
        elevation_factor = max(0.3, min(1.0, elevation_factor))
        
        # Seasonal growth effect
        density = base_density * elevation_factor * seasonal_growth
        
        return max(min(density, 1.0), 0.1)
    
    def calculate_slope_and_aspect(self, point: GeographicPoint) -> Tuple[float, float]:
        """
        Calculate slope angle and aspect for a given point.
        In practice, this would use high-resolution DEM data.
        
        Args:
            point: GeographicPoint object
            
        Returns:
            Tuple of (slope_angle, aspect) in degrees
        """
        # Simplified slope calculation based on elevation patterns
        # In practice, this would use gradient calculation from DEM
        
        # Sierra Nevada - steeper slopes
        if -120.0 <= point.longitude <= -118.0 and 35.0 <= point.latitude <= 42.0:
            slope = np.random.uniform(15, 45)
            aspect = np.random.uniform(180, 270)  # South to West facing
        # Coastal areas - gentler slopes
        elif point.longitude <= -120.0:
            slope = np.random.uniform(0, 15)
            aspect = np.random.uniform(0, 360)
        # Central Valley - very gentle slopes
        elif -122.0 <= point.longitude <= -118.0 and 35.0 <= point.latitude <= 40.0:
            slope = np.random.uniform(0, 5)
            aspect = np.random.uniform(0, 360)
        # Desert areas - moderate slopes
        else:
            slope = np.random.uniform(5, 25)
            aspect = np.random.uniform(0, 360)
        
        return slope, aspect
    
    def assess_fire_risk(self, point: GeographicPoint,
                        conditions: AtmosphericConditions,
                        days_since_rain: int = 0,
                        seasonal_precipitation: float = 0.0) -> FireRiskAssessment:
        """
        Assess fire risk for a specific location and conditions.
        
        Args:
            point: GeographicPoint object
            conditions: AtmosphericConditions object
            days_since_rain: Days since last significant rainfall
            seasonal_precipitation: Seasonal precipitation total (mm)
            
        Returns:
            FireRiskAssessment object
        """
        # Determine vegetation type
        vegetation_type = self.determine_vegetation_type(point)
        
        # Calculate fuel moisture
        fuel_moisture = self.calculate_fuel_moisture(
            point, conditions, vegetation_type, days_since_rain
        )
        
        # Calculate drought index
        drought_index = self.calculate_drought_index(
            point, conditions, days_since_rain, seasonal_precipitation
        )
        
        # Calculate vegetation density
        vegetation_density = self.calculate_vegetation_density(point, vegetation_type)
        
        # Calculate slope and aspect
        slope_angle, aspect = self.calculate_slope_and_aspect(point)
        
        # Create fire risk factors
        risk_factors = FireRiskFactors(
            temperature=conditions.temperature,
            humidity=conditions.humidity,
            wind_speed=conditions.wind_speed,
            precipitation=conditions.precipitation,
            fuel_moisture=fuel_moisture,
            vegetation_density=vegetation_density,
            slope_angle=slope_angle,
            aspect=aspect,
            elevation=point.elevation,
            drought_index=drought_index
        )
        
        # Calculate risk score and level
        risk_score = risk_factors.calculate_risk_score()
        risk_level = risk_factors.get_risk_level()
        
        # Calculate confidence based on data quality
        confidence = self._calculate_assessment_confidence(
            conditions, days_since_rain, vegetation_type
        )
        
        # Generate recommendations
        recommendations = self._generate_recommendations(
            risk_level, risk_factors, vegetation_type
        )
        
        assessment = FireRiskAssessment(
            location=point,
            assessment_time=datetime.now(),
            risk_factors=risk_factors,
            risk_level=risk_level,
            risk_score=risk_score,
            confidence=confidence,
            recommendations=recommendations
        )
        
        self.logger.log_fire_risk_assessment(
            {"lat": point.latitude, "lon": point.longitude},
            risk_level.value,
            {
                "temperature": conditions.temperature,
                "humidity": conditions.humidity,
                "wind_speed": conditions.wind_speed,
                "fuel_moisture": fuel_moisture,
                "drought_index": drought_index,
                "vegetation_type": vegetation_type
            }
        )
        
        return assessment
    
    def _calculate_assessment_confidence(self, conditions: AtmosphericConditions,
                                       days_since_rain: int,
                                       vegetation_type: str) -> float:
        """Calculate confidence in the fire risk assessment."""
        confidence = 0.8  # Base confidence
        
        # Reduce confidence if data is incomplete
        if conditions.visibility < 5.0:  # Poor visibility
            confidence -= 0.1
        
        if days_since_rain > 30:  # Old rain data
            confidence -= 0.1
        
        if vegetation_type == "unknown":  # Unknown vegetation
            confidence -= 0.2
        
        return max(min(confidence, 1.0), 0.0)
    
    def _generate_recommendations(self, risk_level: FireRiskLevel,
                                risk_factors: FireRiskFactors,
                                vegetation_type: str) -> List[str]:
        """Generate fire risk mitigation recommendations."""
        recommendations = []
        
        if risk_level in [FireRiskLevel.HIGH, FireRiskLevel.VERY_HIGH, FireRiskLevel.EXTREME]:
            recommendations.append("Implement fire restrictions and closures")
            recommendations.append("Increase fire patrol and monitoring")
            recommendations.append("Prepare evacuation plans")
        
        if risk_factors.wind_speed > 10.0:
            recommendations.append("Monitor wind conditions closely")
            recommendations.append("Consider wind-driven fire spread potential")
        
        if risk_factors.fuel_moisture < 10.0:
            recommendations.append("Implement fuel moisture monitoring")
            recommendations.append("Consider prescribed burning restrictions")
        
        if risk_factors.drought_index > 0.7:
            recommendations.append("Implement water conservation measures")
            recommendations.append("Monitor drought conditions")
        
        if risk_factors.slope_angle > 30.0:
            recommendations.append("Consider slope effects on fire spread")
            recommendations.append("Prepare for rapid fire spread uphill")
        
        if vegetation_type in ["chaparral", "coniferous_forest"]:
            recommendations.append("Monitor high-flammability vegetation")
            recommendations.append("Prepare for intense fire behavior")
        
        if not recommendations:
            recommendations.append("Continue normal fire management practices")
            recommendations.append("Monitor conditions for changes")
        
        return recommendations
    
    def run_fire_risk_simulation(self, simulation: ClimateSimulation,
                               days_since_rain: int = 0,
                               seasonal_precipitation: float = 0.0) -> List[FireRiskAssessment]:
        """
        Run fire risk assessment for all points in a climate simulation.
        
        Args:
            simulation: ClimateSimulation object
            days_since_rain: Days since last significant rainfall
            seasonal_precipitation: Seasonal precipitation total (mm)
            
        Returns:
            List of FireRiskAssessment objects
        """
        assessments = []
        
        for forecast in simulation.weather_forecasts:
            # Use the first (current) weather condition for assessment
            if forecast.conditions:
                current_conditions = forecast.conditions[0]
                
                assessment = self.assess_fire_risk(
                    forecast.location,
                    current_conditions,
                    days_since_rain,
                    seasonal_precipitation
                )
                assessments.append(assessment)
        
        return assessments
    
    def predict_fire_spread(self, ignition_point: GeographicPoint,
                          conditions: AtmosphericConditions,
                          vegetation_type: str,
                          time_hours: float = 24.0) -> Dict[str, Any]:
        """
        Predict fire spread from an ignition point.
        
        Args:
            ignition_point: GeographicPoint where fire starts
            conditions: AtmosphericConditions
            vegetation_type: Type of vegetation
            time_hours: Time for spread prediction (hours)
            
        Returns:
            Dictionary with spread prediction results
        """
        veg_type = self.vegetation_types.VEGETATION_TYPES[vegetation_type]
        
        # Calculate spread rate based on conditions
        base_spread_rate = veg_type.spread_rate  # m/s
        
        # Wind effect on spread rate
        wind_factor = 1.0 + (conditions.wind_speed / 10.0) * 2.0
        
        # Temperature effect
        temp_factor = 1.0 + (conditions.temperature - 20.0) / 50.0
        
        # Humidity effect
        humidity_factor = 1.0 - (conditions.humidity / 100.0) * 0.5
        
        # Calculate effective spread rate
        effective_spread_rate = base_spread_rate * wind_factor * temp_factor * humidity_factor
        
        # Calculate spread distance
        spread_distance = effective_spread_rate * time_hours * 3600  # Convert to meters
        
        # Calculate area (simplified as circular)
        spread_area = np.pi * (spread_distance ** 2)  # m²
        
        return {
            "spread_distance_m": spread_distance,
            "spread_area_m2": spread_area,
            "spread_rate_ms": effective_spread_rate,
            "time_hours": time_hours,
            "ignition_point": ignition_point,
            "vegetation_type": vegetation_type
        }
