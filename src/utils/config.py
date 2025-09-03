"""
Configuration management for the climate model.
"""

import os
from typing import Optional
from pydantic import BaseSettings, Field


class ClimateModelConfig(BaseSettings):
    """Configuration settings for the climate model."""
    
    # API Configuration
    api_host: str = Field(default="0.0.0.0", env="API_HOST")
    api_port: int = Field(default=8000, env="API_PORT")
    api_workers: int = Field(default=4, env="API_WORKERS")
    
    # Database Configuration
    database_url: str = Field(
        default="postgresql://climate:climate@localhost:5432/climate_model",
        env="DATABASE_URL"
    )
    
    # Redis Configuration
    redis_url: str = Field(default="redis://localhost:6379/0", env="REDIS_URL")
    
    # Celery Configuration
    celery_broker_url: str = Field(default="redis://localhost:6379/0", env="CELERY_BROKER_URL")
    celery_result_backend: str = Field(default="redis://localhost:6379/0", env="CELERY_RESULT_BACKEND")
    
    # Climate Model Configuration
    model_resolution: float = Field(default=0.1, env="MODEL_RESOLUTION")  # degrees
    simulation_timestep: int = Field(default=3600, env="SIMULATION_TIMESTEP")  # seconds
    max_simulation_days: int = Field(default=30, env="MAX_SIMULATION_DAYS")
    
    # California Geographic Bounds
    california_bounds: dict = Field(
        default={
            "north": 42.0,
            "south": 32.5,
            "east": -114.0,
            "west": -124.5
        }
    )
    
    # Data Sources
    weather_data_source: str = Field(default="noaa", env="WEATHER_DATA_SOURCE")
    elevation_data_source: str = Field(default="usgs", env="ELEVATION_DATA_SOURCE")
    
    # Logging Configuration
    log_level: str = Field(default="INFO", env="LOG_LEVEL")
    log_format: str = Field(default="json", env="LOG_FORMAT")
    
    # Monitoring
    enable_metrics: bool = Field(default=True, env="ENABLE_METRICS")
    metrics_port: int = Field(default=9090, env="METRICS_PORT")
    
    class Config:
        env_file = ".env"
        case_sensitive = False


# Global configuration instance
config = ClimateModelConfig()
