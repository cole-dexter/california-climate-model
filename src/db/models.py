"""
SQLAlchemy 2.0 ORM models for time-series weather observations,
cumulative daily Canadian FWI tracking, simulation runs, and alert history.
"""

from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Float, Boolean, DateTime, Date, Integer, Text, Index, LargeBinary
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all climate model database tables."""


class StationObservation(Base):
    """Hourly weather observations (live NOAA METAR or simulated) per station."""

    __tablename__ = "station_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(String(16), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    source: Mapped[str] = mapped_column(String(32), default="noaa_nws")
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    elevation_m: Mapped[float] = mapped_column(Float, default=0.0)
    temperature_c: Mapped[float] = mapped_column(Float)
    humidity_pct: Mapped[float] = mapped_column(Float)
    pressure_hpa: Mapped[float] = mapped_column(Float)
    wind_speed_ms: Mapped[float] = mapped_column(Float)
    wind_direction_deg: Mapped[float] = mapped_column(Float)
    precipitation_mm_hr: Mapped[float] = mapped_column(Float, default=0.0)
    vpd_kpa: Mapped[float] = mapped_column(Float, default=0.0)
    description: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    __table_args__ = (
        Index("ix_obs_station_time", "station_id", "observed_at"),
    )


class DailyFWIState(Base):
    """
    Stateful day-over-day Canadian FWI moisture codes (FFMC, DMC, DC) and
    derived fire danger indices per California station.
    """

    __tablename__ = "daily_fwi_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(String(16), index=True)
    obs_date: Mapped[date] = mapped_column(Date, index=True)
    temperature_c: Mapped[float] = mapped_column(Float)
    humidity_pct: Mapped[float] = mapped_column(Float)
    wind_speed_ms: Mapped[float] = mapped_column(Float)
    rain_24h_mm: Mapped[float] = mapped_column(Float, default=0.0)
    ffmc: Mapped[float] = mapped_column(Float)
    dmc: Mapped[float] = mapped_column(Float)
    dc: Mapped[float] = mapped_column(Float)
    isi: Mapped[float] = mapped_column(Float)
    bui: Mapped[float] = mapped_column(Float)
    fwi: Mapped[float] = mapped_column(Float)
    dsr: Mapped[float] = mapped_column(Float)
    fosberg_ffwi: Mapped[float] = mapped_column(Float)
    hdw_index: Mapped[float] = mapped_column(Float)
    red_flag_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_level: Mapped[str] = mapped_column(String(24))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_fwi_station_date", "station_id", "obs_date", unique=True),
    )


class SimulationRun(Base):
    """Audit log and summary metrics for distributed/tiled/Monte Carlo simulations."""

    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    simulation_type: Mapped[str] = mapped_column(String(32))
    scenario: Mapped[str] = mapped_column(String(32), default="baseline")
    status: Mapped[str] = mapped_column(String(24), default="completed")
    grid_points: Mapped[int] = mapped_column(Integer, default=0)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AlertEvent(Base):
    """Log of triggered fire danger / Red Flag alerts and webhook delivery status."""

    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(String(32), index=True)
    alert_type: Mapped[str] = mapped_column(String(48))
    severity: Mapped[str] = mapped_column(String(24))
    message: Mapped[str] = mapped_column(Text)
    fwi: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    channel: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class MonitoredAddress(Base):
    """
    User-configured California addresses for automated proximity alerting
    with per-incident-type radius preferences (miles) and thresholds.
    """

    __tablename__ = "monitored_addresses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column(String(80))
    address: Mapped[str] = mapped_column(String(256))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    wildfire_radius_miles: Mapped[float] = mapped_column(Float, default=25.0)
    red_flag_radius_miles: Mapped[float] = mapped_column(Float, default=35.0)
    smoke_radius_miles: Mapped[float] = mapped_column(Float, default=50.0)
    heat_flood_radius_miles: Mapped[float] = mapped_column(Float, default=30.0)
    aqi_threshold: Mapped[float] = mapped_column(Float, default=100.0)
    min_fire_risk: Mapped[str] = mapped_column(String(24), default="very_high")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MonitorDelivery(Base):
    """Atomic reservation shared by HTTP workers and the optional local collector."""

    __tablename__ = "monitor_deliveries"

    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    monitor_id: Mapped[int] = mapped_column(Integer, index=True)
    token: Mapped[str] = mapped_column(String(32))
    until_utc: Mapped[datetime] = mapped_column(DateTime, index=True)


class DiscoveryForecast(Base):
    """First forecast for a Pacific station-day, paired once with delayed WFIGS reports."""

    __tablename__ = "discovery_forecasts"

    station_id: Mapped[str] = mapped_column(String(4), primary_key=True)
    target_date: Mapped[date] = mapped_column(Date, primary_key=True)
    issued_utc: Mapped[datetime] = mapped_column(DateTime)
    model_version: Mapped[str] = mapped_column(String(64))
    model_sha256: Mapped[str] = mapped_column(String(64))
    network_sha256: Mapped[str] = mapped_column(String(64))
    inputs_json: Mapped[str] = mapped_column(Text)
    probability: Mapped[float] = mapped_column(Float)
    baseline_probability: Mapped[float] = mapped_column(Float)
    reports: Mapped[Optional[int]] = mapped_column(Integer)
    verified_utc: Mapped[Optional[datetime]] = mapped_column(DateTime)
    outcome_sha256: Mapped[Optional[str]] = mapped_column(String(64))


class LocalRecord(Base):
    """One insert-only issue and one later outcome per 12 UTC target. No monitor identities."""

    __tablename__ = "local_outlook_records"

    target: Mapped[date] = mapped_column(Date, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    saved_utc: Mapped[datetime] = mapped_column(DateTime)
    sha256: Mapped[str] = mapped_column(String(64))
    payload: Mapped[bytes] = mapped_column(LargeBinary)


class LocalAttempt(Base):
    """Record missed or deferred captures so failures do not vanish from the denominator."""

    __tablename__ = "local_outlook_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target: Mapped[date] = mapped_column(Date, index=True)
    attempted_utc: Mapped[datetime] = mapped_column(DateTime)
    operation: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(48))


class MonitorHeartbeat(Base):
    """Latest watch-process summary. No location, channel credentials or alert content."""

    __tablename__ = "monitor_heartbeat"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    completed_utc: Mapped[datetime] = mapped_column(DateTime)
    summary: Mapped[str] = mapped_column(Text)
