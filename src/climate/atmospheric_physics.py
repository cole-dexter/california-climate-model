"""
Atmospheric physics calculations for climate modeling.
"""

import numpy as np
from typing import Tuple, Dict, Any
from dataclasses import dataclass
from .models import AtmosphericConditions, GeographicPoint


@dataclass
class AtmosphericConstants:
    """Physical constants for atmospheric calculations."""
    # Gas constants
    R_DRY_AIR = 287.0  # J/(kg·K)
    R_WATER_VAPOR = 461.5  # J/(kg·K)
    
    # Specific heats
    CP_DRY_AIR = 1004.0  # J/(kg·K)
    CV_DRY_AIR = 717.0  # J/(kg·K)
    
    # Other constants
    GRAVITY = 9.80665  # m/s²
    LAPSE_RATE_DRY = 0.0098  # K/m
    LAPSE_RATE_MOIST = 0.0065  # K/m
    
    # Water properties
    LATENT_HEAT_VAPORIZATION = 2.5e6  # J/kg
    LATENT_HEAT_FUSION = 3.34e5  # J/kg
    
    # Solar radiation
    SOLAR_CONSTANT = 1361.0  # W/m²


class AtmosphericPhysics:
    """Atmospheric physics calculations for climate modeling."""
    
    def __init__(self):
        self.constants = AtmosphericConstants()
    
    def calculate_pressure_at_elevation(self, sea_level_pressure: float, 
                                      elevation: float, 
                                      temperature: float) -> float:
        """
        Calculate atmospheric pressure at a given elevation using the barometric formula.
        
        Args:
            sea_level_pressure: Pressure at sea level (Pa)
            elevation: Elevation above sea level (m)
            temperature: Temperature (K)
            
        Returns:
            Pressure at elevation (Pa)
        """
        # Barometric formula
        pressure = sea_level_pressure * np.exp(
            -(self.constants.GRAVITY * elevation) / 
            (self.constants.R_DRY_AIR * temperature)
        )
        return pressure
    
    def calculate_temperature_at_elevation(self, sea_level_temp: float, 
                                         elevation: float,
                                         lapse_rate: float = None) -> float:
        """
        Calculate temperature at elevation using lapse rate.
        
        Args:
            sea_level_temp: Temperature at sea level (K)
            elevation: Elevation above sea level (m)
            lapse_rate: Temperature lapse rate (K/m), defaults to dry adiabatic
            
        Returns:
            Temperature at elevation (K)
        """
        if lapse_rate is None:
            lapse_rate = self.constants.LAPSE_RATE_DRY
        
        return sea_level_temp - (lapse_rate * elevation)
    
    def calculate_relative_humidity(self, temperature: float, 
                                  dew_point: float) -> float:
        """
        Calculate relative humidity from temperature and dew point.
        
        Args:
            temperature: Air temperature (K)
            dew_point: Dew point temperature (K)
            
        Returns:
            Relative humidity (0-1)
        """
        # Magnus formula for saturation vapor pressure
        def saturation_vapor_pressure(temp):
            return 611.2 * np.exp(
                (17.67 * (temp - 273.15)) / (temp - 29.65)
            )
        
        e_sat = saturation_vapor_pressure(temperature)
        e_actual = saturation_vapor_pressure(dew_point)
        
        return e_actual / e_sat
    
    def calculate_wind_correction_for_elevation(self, surface_wind_speed: float,
                                              elevation: float) -> float:
        """
        Calculate wind speed at elevation using wind profile.
        
        Args:
            surface_wind_speed: Wind speed at surface (m/s)
            elevation: Elevation above ground (m)
            
        Returns:
            Wind speed at elevation (m/s)
        """
        # Logarithmic wind profile
        surface_roughness = 0.1  # m, typical for open terrain
        reference_height = 10.0  # m, standard reference height
        
        if elevation <= 0:
            return surface_wind_speed
        
        wind_speed = surface_wind_speed * (
            np.log(elevation / surface_roughness) / 
            np.log(reference_height / surface_roughness)
        )
        
        return max(wind_speed, 0.0)
    
    def calculate_solar_radiation(self, latitude: float, longitude: float,
                                elevation: float, datetime_obj: Any,
                                cloud_cover: float = 0.0) -> float:
        """
        Calculate solar radiation at a location and time.
        
        Args:
            latitude: Latitude (degrees)
            longitude: Longitude (degrees)
            elevation: Elevation (m)
            datetime_obj: Datetime object
            cloud_cover: Cloud cover fraction (0-1)
            
        Returns:
            Solar radiation (W/m²)
        """
        # Simplified solar radiation calculation
        # In a full implementation, this would include:
        # - Solar declination angle
        # - Hour angle
        # - Atmospheric transmittance
        # - Elevation effects
        
        # Basic solar radiation with cloud reduction
        base_radiation = self.constants.SOLAR_CONSTANT * 0.5  # Simplified
        cloud_reduction = 1.0 - (cloud_cover * 0.7)  # Clouds reduce radiation by up to 70%
        
        return base_radiation * cloud_reduction
    
    def calculate_evapotranspiration(self, temperature: float, humidity: float,
                                   wind_speed: float, solar_radiation: float,
                                   vegetation_type: str = "grass") -> float:
        """
        Calculate evapotranspiration using Penman-Monteith equation.
        
        Args:
            temperature: Air temperature (K)
            humidity: Relative humidity (0-1)
            wind_speed: Wind speed (m/s)
            solar_radiation: Solar radiation (W/m²)
            vegetation_type: Type of vegetation
            
        Returns:
            Evapotranspiration rate (mm/hour)
        """
        # Vegetation coefficients
        vegetation_coeffs = {
            "grass": 0.8,
            "forest": 1.2,
            "desert": 0.3,
            "agricultural": 1.0
        }
        
        coeff = vegetation_coeffs.get(vegetation_type, 0.8)
        
        # Simplified Penman-Monteith calculation
        # In practice, this would be much more complex
        et_rate = coeff * (solar_radiation / 1000.0) * (1.0 - humidity) * (1.0 + wind_speed / 10.0)
        
        return max(et_rate, 0.0)
    
    def calculate_heat_flux(self, temperature: float, humidity: float,
                          wind_speed: float, solar_radiation: float) -> Dict[str, float]:
        """
        Calculate various heat flux components.
        
        Args:
            temperature: Air temperature (K)
            humidity: Relative humidity (0-1)
            wind_speed: Wind speed (m/s)
            solar_radiation: Solar radiation (W/m²)
            
        Returns:
            Dictionary of heat flux components (W/m²)
        """
        # Sensible heat flux (convection)
        sensible_heat = 0.1 * wind_speed * (temperature - 288.15)  # Simplified
        
        # Latent heat flux (evaporation)
        latent_heat = 0.5 * (1.0 - humidity) * solar_radiation  # Simplified
        
        # Ground heat flux (simplified)
        ground_heat = 0.1 * solar_radiation
        
        return {
            "sensible_heat": sensible_heat,
            "latent_heat": latent_heat,
            "ground_heat": ground_heat,
            "net_radiation": solar_radiation - sensible_heat - latent_heat - ground_heat
        }
    
    def calculate_atmospheric_stability(self, temperature: float, 
                                      temperature_gradient: float,
                                      wind_speed: float) -> str:
        """
        Calculate atmospheric stability class.
        
        Args:
            temperature: Air temperature (K)
            temperature_gradient: Temperature gradient (K/m)
            wind_speed: Wind speed (m/s)
            
        Returns:
            Stability class (A-F)
        """
        # Simplified stability classification
        if temperature_gradient < -0.01:  # Strongly unstable
            return "A"
        elif temperature_gradient < -0.005:  # Moderately unstable
            return "B"
        elif temperature_gradient < 0:  # Slightly unstable
            return "C"
        elif temperature_gradient < 0.005:  # Neutral
            return "D"
        elif temperature_gradient < 0.01:  # Slightly stable
            return "E"
        else:  # Moderately stable
            return "F"
    
    def calculate_precipitation_probability(self, humidity: float, 
                                         temperature: float,
                                         pressure: float,
                                         wind_speed: float) -> float:
        """
        Calculate precipitation probability based on atmospheric conditions.
        
        Args:
            humidity: Relative humidity (0-1)
            temperature: Air temperature (K)
            pressure: Atmospheric pressure (Pa)
            wind_speed: Wind speed (m/s)
            
        Returns:
            Precipitation probability (0-1)
        """
        # Simplified precipitation probability calculation
        # In practice, this would use complex cloud physics
        
        # Base probability from humidity
        base_prob = humidity ** 2
        
        # Temperature effect (warmer air can hold more moisture)
        temp_factor = min(temperature / 300.0, 1.2)
        
        # Pressure effect (lower pressure often associated with storms)
        pressure_factor = max(0.8, 1.0 - (pressure - 101325) / 10000)
        
        # Wind effect (convergence can enhance precipitation)
        wind_factor = 1.0 + (wind_speed / 20.0) * 0.2
        
        probability = base_prob * temp_factor * pressure_factor * wind_factor
        
        return min(max(probability, 0.0), 1.0)
