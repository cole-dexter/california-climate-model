"""
Configuration management for the California Climate Model.
"""

from pathlib import Path
from typing import Dict, List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ClimateModelConfig(BaseSettings):
    """Configuration settings for the California Climate Model."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # API Configuration
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_workers: int = Field(default=4)
    cors_origins: List[str] = Field(default_factory=lambda: ["*"])

    # Database Configuration
    database_url: str = Field(
        default="postgresql://climate:climate@localhost:5432/climate_model"
    )

    # Redis Configuration
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Celery Configuration
    celery_broker_url: str = Field(default="redis://localhost:6379/0")
    celery_result_backend: str = Field(default="redis://localhost:6379/0")

    # Climate Model Configuration
    model_resolution: float = Field(default=0.1)  # degrees
    simulation_timestep: int = Field(default=3600)  # seconds
    max_simulation_days: int = Field(default=30)

    # California Geographic Bounds
    california_bounds: Dict[str, float] = Field(
        default_factory=lambda: {
            "north": 42.0,
            "south": 32.5,
            "east": -114.1,
            "west": -124.5,
        }
    )

    # Data Sources & Directory
    data_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "data"
    )
    weather_data_source: str = Field(default="noaa")
    elevation_data_source: str = Field(default="usgs")

    # Logging Configuration
    log_level: str = Field(default="INFO")
    log_format: str = Field(default="json")

    # Monitoring
    enable_metrics: bool = Field(default=True)
    metrics_port: int = Field(default=9090)


# Global configuration instance
config = ClimateModelConfig()
