"""
Configuration management for the California Climate Model.
"""

from pathlib import Path
from typing import Dict, List, Optional
from pydantic import Field, SecretStr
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
    home_server_mode: bool = False
    home_allowed_hosts: List[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])

    # Database Configuration (supports PostgreSQL in Docker/k8s or SQLite locally)
    database_url: str = Field(default="sqlite:///./california_climate.db")
    postgres_password: Optional[SecretStr] = Field(default=None, exclude=True)

    # Redis & Celery Configuration
    redis_url: str = Field(default="redis://localhost:6379/0")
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

    # Data Sources & Live Feeds (zero-key public U.S. government APIs)
    data_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "data"
    )
    weather_data_source: str = Field(default="noaa")
    elevation_data_source: str = Field(default="usgs")
    live_data_timeout_seconds: float = Field(default=8.0)
    nws_user_agent: str = Field(
        default="(california-climate-model, https://github.com/cole-dexter/california-climate-model)"
    )

    # Homelab Alerting Channels (all optional, free self-hosted or community services)
    alert_webhook_url: Optional[str] = Field(default=None)
    ntfy_url: Optional[str] = Field(default=None)
    discord_webhook_url: Optional[str] = Field(default=None)
    slack_webhook_url: Optional[str] = Field(default=None)
    home_assistant_url: Optional[str] = Field(default=None)
    home_assistant_token: Optional[str] = Field(default=None)
    home_assistant_notify_service: str = Field(default="notify.notify")
    apprise_urls: Optional[str] = Field(
        default=None,
        description="Comma-separated Apprise universal notification URLs (tgram://, pover://, gotify://, mailto://, etc.)",
    )
    alert_min_risk_level: str = Field(default="very_high")
    alert_cooldown_minutes: int = Field(default=60, ge=0, le=1440)

    # Logging & Monitoring
    log_level: str = Field(default="INFO")
    log_format: str = Field(default="json")
    enable_metrics: bool = Field(default=True)
    metrics_port: int = Field(default=9090)


# Global configuration instance
config = ClimateModelConfig()
