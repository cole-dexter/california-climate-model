"""
Weather simulation engine for California climate modeling.
"""

import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict, Any, Tuple, Optional
from dataclasses import dataclass
import xarray as xr

from .models import (
    GeographicPoint, AtmosphericConditions, ClimateGrid, 
    WeatherForecast, ClimateSimulation
)
from .atmospheric_physics import AtmosphericPhysics
from ..utils.logging import ClimateModelLogger


@dataclass
class CaliforniaClimateZones:
    """California climate zone definitions."""
    ZONES = {
        "coastal": {
            "bounds": {"north": 42.0, "south": 32.5, "east": -120.0, "west": -124.5},
            "characteristics": {
                "temperature_range": (10, 25),  # °C
                "humidity_range": (60, 90),     # %
                "precipitation_annual": 500,    # mm
                "wind_pattern": "onshore"
            }
        },
        "central_valley": {
            "bounds": {"north": 40.0, "south": 35.0, "east": -118.0, "west": -122.0},
            "characteristics": {
                "temperature_range": (5, 35),   # °C
                "humidity_range": (40, 80),     # %
                "precipitation_annual": 300,    # mm
                "wind_pattern": "variable"
            }
        },
        "sierra_nevada": {
            "bounds": {"north": 42.0, "south": 35.0, "east": -118.0, "west": -120.0},
            "characteristics": {
                "temperature_range": (-10, 20), # °C
                "humidity_range": (50, 85),     # %
                "precipitation_annual": 1000,   # mm
                "wind_pattern": "mountain"
            }
        },
        "desert": {
            "bounds": {"north": 37.0, "south": 32.5, "east": -114.0, "west": -118.0},
            "characteristics": {
                "temperature_range": (10, 45),  # °C
                "humidity_range": (20, 60),     # %
                "precipitation_annual": 100,    # mm
                "wind_pattern": "dry"
            }
        }
    }


class WeatherSimulationEngine:
    """Main weather simulation engine for California climate modeling."""
    
    def __init__(self):
        self.physics = AtmosphericPhysics()
        self.logger = ClimateModelLogger("weather_engine")
        self.climate_zones = CaliforniaClimateZones()
    
    def create_california_grid(self, resolution: float = 0.1) -> ClimateGrid:
        """
        Create a grid covering California with specified resolution.
        
        Args:
            resolution: Grid resolution in degrees
            
        Returns:
            ClimateGrid object
        """
        bounds = {
            "north": 42.0,
            "south": 32.5,
            "east": -114.0,
            "west": -124.5
        }
        
        # Generate grid points
        lats = np.arange(bounds["south"], bounds["north"] + resolution, resolution)
        lons = np.arange(bounds["west"], bounds["east"] + resolution, resolution)
        
        points = []
        for lat in lats:
            for lon in lons:
                # Estimate elevation (simplified - in practice would use DEM data)
                elevation = self._estimate_elevation(lat, lon)
                points.append(GeographicPoint(lat, lon, elevation))
        
        return ClimateGrid(
            points=points,
            resolution=resolution,
            bounds=bounds
        )
    
    def _estimate_elevation(self, latitude: float, longitude: float) -> float:
        """
        Estimate elevation for a given coordinate (simplified).
        In practice, this would use high-resolution DEM data.
        """
        # Simplified elevation estimation based on California geography
        # Sierra Nevada mountains
        if -120.0 <= longitude <= -118.0 and 35.0 <= latitude <= 42.0:
            return 2000.0 + (latitude - 35.0) * 200.0
        
        # Coastal areas
        if longitude <= -120.0:
            return 100.0
        
        # Central Valley
        if -122.0 <= longitude <= -118.0 and 35.0 <= latitude <= 40.0:
            return 50.0
        
        # Desert areas
        if longitude >= -118.0:
            return 500.0
        
        return 200.0  # Default elevation
    
    def determine_climate_zone(self, point: GeographicPoint) -> str:
        """
        Determine the climate zone for a given geographic point.
        
        Args:
            point: GeographicPoint object
            
        Returns:
            Climate zone name
        """
        for zone_name, zone_data in self.climate_zones.ZONES.items():
            bounds = zone_data["bounds"]
            if (bounds["south"] <= point.latitude <= bounds["north"] and
                bounds["west"] <= point.longitude <= bounds["east"]):
                return zone_name
        
        return "central_valley"  # Default zone
    
    def simulate_weather_conditions(self, point: GeographicPoint, 
                                  datetime_obj: datetime,
                                  climate_zone: str = None) -> AtmosphericConditions:
        """
        Simulate weather conditions for a specific point and time.
        
        Args:
            point: GeographicPoint object
            datetime_obj: Datetime for simulation
            climate_zone: Climate zone (if None, will be determined)
            
        Returns:
            AtmosphericConditions object
        """
        if climate_zone is None:
            climate_zone = self.determine_climate_zone(point)
        
        zone_chars = self.climate_zones.ZONES[climate_zone]["characteristics"]
        
        # Base conditions from climate zone
        temp_range = zone_chars["temperature_range"]
        humidity_range = zone_chars["humidity_range"]
        
        # Seasonal variations
        seasonal_temp = self._calculate_seasonal_temperature(datetime_obj, temp_range)
        seasonal_humidity = self._calculate_seasonal_humidity(datetime_obj, humidity_range)
        
        # Elevation effects
        elevation_temp = self.physics.calculate_temperature_at_elevation(
            seasonal_temp + 273.15, point.elevation
        ) - 273.15
        
        # Diurnal variations
        diurnal_temp = self._calculate_diurnal_temperature(datetime_obj, elevation_temp)
        
        # Calculate other atmospheric parameters
        pressure = self.physics.calculate_pressure_at_elevation(
            101325, point.elevation, diurnal_temp + 273.15
        ) / 100  # Convert to hPa
        
        wind_speed = self._calculate_wind_speed(point, climate_zone, datetime_obj)
        wind_direction = self._calculate_wind_direction(point, climate_zone, datetime_obj)
        
        precipitation = self._calculate_precipitation(
            point, climate_zone, datetime_obj, seasonal_humidity
        )
        
        cloud_cover = self._calculate_cloud_cover(
            precipitation, seasonal_humidity, wind_speed
        )
        
        visibility = self._calculate_visibility(cloud_cover, precipitation, point.elevation)
        uv_index = self._calculate_uv_index(point, datetime_obj, cloud_cover)
        
        return AtmosphericConditions(
            temperature=diurnal_temp,
            humidity=seasonal_humidity,
            pressure=pressure,
            wind_speed=wind_speed,
            wind_direction=wind_direction,
            precipitation=precipitation,
            cloud_cover=cloud_cover,
            visibility=visibility,
            uv_index=uv_index
        )
    
    def _calculate_seasonal_temperature(self, datetime_obj: datetime, 
                                      temp_range: Tuple[float, float]) -> float:
        """Calculate seasonal temperature variation."""
        # Day of year (1-365)
        day_of_year = datetime_obj.timetuple().tm_yday
        
        # Seasonal cycle (simplified)
        seasonal_factor = np.sin(2 * np.pi * (day_of_year - 80) / 365)
        
        # Temperature range
        temp_min, temp_max = temp_range
        base_temp = (temp_min + temp_max) / 2
        temp_amplitude = (temp_max - temp_min) / 2
        
        return base_temp + temp_amplitude * seasonal_factor
    
    def _calculate_seasonal_humidity(self, datetime_obj: datetime, 
                                   humidity_range: Tuple[float, float]) -> float:
        """Calculate seasonal humidity variation."""
        day_of_year = datetime_obj.timetuple().tm_yday
        
        # California has wet winters and dry summers
        seasonal_factor = np.cos(2 * np.pi * (day_of_year - 80) / 365)
        
        humidity_min, humidity_max = humidity_range
        base_humidity = (humidity_min + humidity_max) / 2
        humidity_amplitude = (humidity_max - humidity_min) / 2
        
        return base_humidity + humidity_amplitude * seasonal_factor
    
    def _calculate_diurnal_temperature(self, datetime_obj: datetime, 
                                     base_temp: float) -> float:
        """Calculate diurnal temperature variation."""
        hour = datetime_obj.hour + datetime_obj.minute / 60.0
        
        # Diurnal cycle (minimum at 6 AM, maximum at 2 PM)
        diurnal_factor = np.sin(2 * np.pi * (hour - 6) / 24)
        
        # Temperature amplitude (typically 10-15°C in California)
        temp_amplitude = 12.0
        
        return base_temp + temp_amplitude * diurnal_factor
    
    def _calculate_wind_speed(self, point: GeographicPoint, 
                            climate_zone: str, datetime_obj: datetime) -> float:
        """Calculate wind speed based on location and time."""
        base_wind = {
            "coastal": 5.0,
            "central_valley": 3.0,
            "sierra_nevada": 8.0,
            "desert": 4.0
        }.get(climate_zone, 3.0)
        
        # Elevation effect
        elevation_wind = self.physics.calculate_wind_correction_for_elevation(
            base_wind, point.elevation
        )
        
        # Diurnal variation (stronger winds during day)
        hour = datetime_obj.hour
        diurnal_factor = 1.0 + 0.3 * np.sin(2 * np.pi * (hour - 6) / 24)
        
        # Add some randomness
        random_factor = np.random.normal(1.0, 0.2)
        
        return max(elevation_wind * diurnal_factor * random_factor, 0.0)
    
    def _calculate_wind_direction(self, point: GeographicPoint, 
                                climate_zone: str, datetime_obj: datetime) -> float:
        """Calculate wind direction based on location and time."""
        # Simplified wind patterns for California
        if climate_zone == "coastal":
            # Onshore/offshore winds
            hour = datetime_obj.hour
            if 6 <= hour <= 18:  # Daytime - onshore
                return 270.0  # West
            else:  # Nighttime - offshore
                return 90.0   # East
        
        elif climate_zone == "sierra_nevada":
            # Mountain winds
            return 180.0  # South
        
        else:
            # Variable winds
            return np.random.uniform(0, 360)
    
    def _calculate_precipitation(self, point: GeographicPoint, 
                              climate_zone: str, datetime_obj: datetime,
                              humidity: float) -> float:
        """Calculate precipitation rate."""
        # Seasonal precipitation patterns
        day_of_year = datetime_obj.timetuple().tm_yday
        
        # California has wet winters (Nov-Mar)
        if 305 <= day_of_year or day_of_year <= 90:  # Winter months
            base_precip = 2.0  # mm/hour
        else:
            base_precip = 0.1  # mm/hour
        
        # Climate zone adjustments
        zone_multipliers = {
            "coastal": 1.5,
            "central_valley": 0.8,
            "sierra_nevada": 2.0,
            "desert": 0.3
        }
        
        base_precip *= zone_multipliers.get(climate_zone, 1.0)
        
        # Humidity effect
        humidity_factor = (humidity / 100.0) ** 2
        
        # Random precipitation events
        if np.random.random() < 0.1 * humidity_factor:  # 10% chance when humid
            return base_precip * np.random.exponential(2.0)
        
        return 0.0
    
    def _calculate_cloud_cover(self, precipitation: float, 
                             humidity: float, wind_speed: float) -> float:
        """Calculate cloud cover percentage."""
        # Base cloud cover from humidity
        base_cloud = humidity * 0.8
        
        # Precipitation increases cloud cover
        if precipitation > 0:
            base_cloud = min(100.0, base_cloud + 30.0)
        
        # Wind can affect cloud formation
        wind_factor = 1.0 + (wind_speed / 20.0) * 0.2
        
        return min(max(base_cloud * wind_factor, 0.0), 100.0)
    
    def _calculate_visibility(self, cloud_cover: float, 
                           precipitation: float, elevation: float) -> float:
        """Calculate visibility in kilometers."""
        # Base visibility
        base_visibility = 15.0  # km
        
        # Cloud cover effect
        cloud_factor = 1.0 - (cloud_cover / 100.0) * 0.5
        
        # Precipitation effect
        if precipitation > 0:
            precip_factor = max(0.1, 1.0 - precipitation / 10.0)
        else:
            precip_factor = 1.0
        
        # Elevation effect (higher = better visibility)
        elevation_factor = 1.0 + (elevation / 1000.0) * 0.1
        
        visibility = base_visibility * cloud_factor * precip_factor * elevation_factor
        
        return max(min(visibility, 50.0), 0.1)
    
    def _calculate_uv_index(self, point: GeographicPoint, 
                          datetime_obj: datetime, cloud_cover: float) -> float:
        """Calculate UV index."""
        # Solar elevation angle (simplified)
        day_of_year = datetime_obj.timetuple().tm_yday
        hour = datetime_obj.hour + datetime_obj.minute / 60.0
        
        # Simplified solar elevation calculation
        solar_elevation = 90.0 - abs(point.latitude - 23.5 * np.sin(2 * np.pi * day_of_year / 365))
        solar_elevation -= abs(hour - 12) * 15.0  # Hour angle effect
        
        if solar_elevation <= 0:
            return 0.0
        
        # Base UV index
        base_uv = (solar_elevation / 90.0) * 11.0
        
        # Cloud cover reduction
        cloud_factor = 1.0 - (cloud_cover / 100.0) * 0.7
        
        # Elevation effect (higher = more UV)
        elevation_factor = 1.0 + (point.elevation / 1000.0) * 0.1
        
        uv_index = base_uv * cloud_factor * elevation_factor
        
        return max(min(uv_index, 11.0), 0.0)
    
    def generate_weather_forecast(self, point: GeographicPoint,
                                start_time: datetime,
                                duration_hours: int = 24,
                                timestep_hours: int = 1) -> WeatherForecast:
        """
        Generate a weather forecast for a specific location and time period.
        
        Args:
            point: GeographicPoint object
            start_time: Start time for forecast
            duration_hours: Forecast duration in hours
            timestep_hours: Time step between forecast points
            
        Returns:
            WeatherForecast object
        """
        conditions = []
        current_time = start_time
        end_time = start_time + timedelta(hours=duration_hours)
        
        while current_time <= end_time:
            condition = self.simulate_weather_conditions(point, current_time)
            conditions.append(condition)
            current_time += timedelta(hours=timestep_hours)
        
        return WeatherForecast(
            location=point,
            start_time=start_time,
            end_time=end_time,
            timestep=timedelta(hours=timestep_hours),
            conditions=conditions
        )
    
    def run_climate_simulation(self, simulation_id: str,
                             start_time: datetime,
                             duration_days: int = 7,
                             grid_resolution: float = 0.1) -> ClimateSimulation:
        """
        Run a complete climate simulation for California.
        
        Args:
            simulation_id: Unique simulation identifier
            start_time: Simulation start time
            duration_days: Simulation duration in days
            grid_resolution: Grid resolution in degrees
            
        Returns:
            ClimateSimulation object
        """
        self.logger.log_simulation_start(simulation_id, {
            "start_time": start_time.isoformat(),
            "duration_days": duration_days,
            "grid_resolution": grid_resolution
        })
        
        # Create grid
        grid = self.create_california_grid(grid_resolution)
        
        # Generate forecasts for each grid point
        weather_forecasts = []
        for point in grid.points[::10]:  # Sample every 10th point for performance
            forecast = self.generate_weather_forecast(
                point, start_time, duration_days * 24, 6  # 6-hour timesteps
            )
            weather_forecasts.append(forecast)
        
        # Create simulation result
        simulation = ClimateSimulation(
            simulation_id=simulation_id,
            start_time=start_time,
            end_time=start_time + timedelta(days=duration_days),
            grid=grid,
            weather_forecasts=weather_forecasts,
            fire_risk_assessments=[],  # Will be populated by fire risk service
            metadata={
                "grid_resolution": grid_resolution,
                "total_points": len(grid.points),
                "forecast_points": len(weather_forecasts)
            }
        )
        
        self.logger.log_simulation_complete(simulation_id, 0.0, {
            "total_forecasts": len(weather_forecasts),
            "grid_points": len(grid.points)
        })
        
        return simulation
