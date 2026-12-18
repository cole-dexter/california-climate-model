"""
Database engine, session management, and stateful FWI persistence helpers.
Supports PostgreSQL (Docker/k8s/Proxmox) and automatic SQLite fallback locally.
"""

from contextlib import contextmanager
from datetime import date, datetime
from typing import Dict, Any, Generator, List, Optional
from sqlalchemy import create_engine, delete, select, desc
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, Session

from ..utils.config import config
from ..climate.models import AtmosphericConditions
from ..fire_risk.fire_indices import (
    calculate_ffmc,
    calculate_dmc,
    calculate_dc,
    calculate_isi,
    calculate_bui,
    calculate_fwi,
    calculate_fosberg_ffwi,
    calculate_hdw_index,
)
from .models import Base, StationObservation, DailyFWIState, SimulationRun, AlertEvent, MonitoredAddress, MonitorDelivery


def _build_engine(db_url: Optional[str] = None):
    url = make_url(db_url or config.database_url)
    if url.get_backend_name() == "postgresql" and url.password is None and config.postgres_password:
        # Keep the raw password out of ConfigMaps and handle URL delimiters literally.
        url = url.set(password=config.postgres_password.get_secret_value())
    connect_args = {"check_same_thread": False} if url.get_backend_name() == "sqlite" else {}
    return create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(custom_engine=None) -> None:
    """Create all database tables if they do not exist."""
    target = custom_engine or engine
    Base.metadata.create_all(bind=target)


@contextmanager
def get_session(custom_session_factory=None) -> Generator[Session, None, None]:
    """Context manager yielding a transactional SQLAlchemy session."""
    factory = custom_session_factory or SessionLocal
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def save_station_observation(
    session: Session,
    station_id: str,
    latitude: float,
    longitude: float,
    elevation_m: float,
    conditions: AtmosphericConditions,
    observed_at: Optional[datetime] = None,
    source: str = "noaa_nws",
    description: Optional[str] = None,
) -> StationObservation:
    """Persist a station weather observation."""
    obs = StationObservation(
        station_id=station_id,
        observed_at=observed_at or datetime.utcnow(),
        source=source,
        latitude=latitude,
        longitude=longitude,
        elevation_m=elevation_m,
        temperature_c=conditions.temperature,
        humidity_pct=conditions.humidity,
        pressure_hpa=conditions.pressure,
        wind_speed_ms=conditions.wind_speed,
        wind_direction_deg=conditions.wind_direction,
        precipitation_mm_hr=conditions.precipitation,
        vpd_kpa=conditions.vpd_kpa,
        description=description,
    )
    session.add(obs)
    return obs


def update_daily_fwi_state(
    session: Session,
    station_id: str,
    conditions: AtmosphericConditions,
    obs_date: Optional[date] = None,
    rain_24h_mm: Optional[float] = None,
) -> DailyFWIState:
    """
    Advance the cumulative day-over-day Canadian FWI moisture codes (FFMC, DMC, DC)
    for a station using its previous persisted day's codes (or Van Wagner defaults
    for the very first record).
    """
    target_date = obs_date or date.today()
    rain_mm = rain_24h_mm if rain_24h_mm is not None else conditions.precipitation * 24.0
    wind_kmh = conditions.wind_speed * 3.6

    # Look up most recent prior day's state
    prev_stmt = (
        select(DailyFWIState)
        .where(DailyFWIState.station_id == station_id, DailyFWIState.obs_date < target_date)
        .order_by(desc(DailyFWIState.obs_date))
        .limit(1)
    )
    prev = session.execute(prev_stmt).scalar_one_or_none()
    prev_ffmc = prev.ffmc if prev else 85.0
    prev_dmc = prev.dmc if prev else 35.0
    prev_dc = prev.dc if prev else 150.0

    ffmc = calculate_ffmc(conditions.temperature, conditions.humidity, wind_kmh, rain_mm, prev_ffmc)
    dmc = calculate_dmc(conditions.temperature, conditions.humidity, rain_mm, target_date.month, prev_dmc)
    dc = calculate_dc(conditions.temperature, rain_mm, target_date.month, prev_dc)
    isi = calculate_isi(ffmc, wind_kmh)
    bui = calculate_bui(dmc, dc)
    fwi, dsr = calculate_fwi(isi, bui)
    ffwi = calculate_fosberg_ffwi(conditions.temperature, conditions.humidity, conditions.wind_speed)
    hdw = calculate_hdw_index(conditions.vpd_kpa, conditions.wind_speed)
    red_flag = bool(
        (conditions.humidity <= 15.0 and conditions.wind_speed >= 11.2 and rain_mm < 1.0)
        or (ffwi >= 55.0 and rain_mm < 0.5)
    )

    if red_flag or fwi >= 38.0:
        risk_level = "extreme"
    elif fwi >= 22.0:
        risk_level = "very_high"
    elif fwi >= 12.0:
        risk_level = "high"
    elif fwi >= 5.0:
        risk_level = "moderate"
    else:
        risk_level = "low"

    # Upsert for (station_id, obs_date)
    existing_stmt = select(DailyFWIState).where(
        DailyFWIState.station_id == station_id, DailyFWIState.obs_date == target_date
    )
    record = session.execute(existing_stmt).scalar_one_or_none()
    if record is None:
        record = DailyFWIState(station_id=station_id, obs_date=target_date)
        session.add(record)

    record.temperature_c = round(conditions.temperature, 2)
    record.humidity_pct = round(conditions.humidity, 1)
    record.wind_speed_ms = round(conditions.wind_speed, 2)
    record.rain_24h_mm = round(rain_mm, 2)
    record.ffmc = round(ffmc, 2)
    record.dmc = round(dmc, 2)
    record.dc = round(dc, 2)
    record.isi = round(isi, 2)
    record.bui = round(bui, 2)
    record.fwi = round(fwi, 2)
    record.dsr = round(dsr, 2)
    record.fosberg_ffwi = round(ffwi, 2)
    record.hdw_index = round(hdw, 2)
    record.red_flag_warning = red_flag
    record.risk_level = risk_level
    record.updated_at = datetime.utcnow()
    session.flush()
    return record


def get_station_fwi_history(
    session: Session, station_id: str, limit: int = 30
) -> List[Dict[str, Any]]:
    """Retrieve recent day-over-day stateful FWI records for a station."""
    stmt = (
        select(DailyFWIState)
        .where(DailyFWIState.station_id == station_id)
        .order_by(desc(DailyFWIState.obs_date))
        .limit(limit)
    )
    rows = session.execute(stmt).scalars().all()
    return [
        {
            "station_id": r.station_id,
            "date": r.obs_date.isoformat(),
            "temperature_c": r.temperature_c,
            "humidity_pct": r.humidity_pct,
            "wind_speed_ms": r.wind_speed_ms,
            "rain_24h_mm": r.rain_24h_mm,
            "ffmc": r.ffmc,
            "dmc": r.dmc,
            "dc": r.dc,
            "isi": r.isi,
            "bui": r.bui,
            "fwi": r.fwi,
            "dsr": r.dsr,
            "fosberg_ffwi": r.fosberg_ffwi,
            "hdw_index": r.hdw_index,
            "red_flag_warning": r.red_flag_warning,
            "risk_level": r.risk_level,
        }
        for r in reversed(rows)
    ]


def record_alert_event(
    session: Session,
    station_id: str,
    alert_type: str,
    severity: str,
    message: str,
    fwi: Optional[float] = None,
    delivered: bool = False,
    channel: Optional[str] = None,
) -> AlertEvent:
    """Persist an alert event to the audit log."""
    ev = AlertEvent(
        station_id=station_id,
        alert_type=alert_type,
        severity=severity,
        message=message,
        fwi=fwi,
        delivered=delivered,
        channel=channel,
    )
    session.add(ev)
    return ev


def get_recent_alerts(session: Session, limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieve recent alert events."""
    stmt = select(AlertEvent).order_by(desc(AlertEvent.created_at)).limit(limit)
    rows = session.execute(stmt).scalars().all()
    return [
        {
            "id": r.id,
            "station_id": r.station_id,
            "alert_type": r.alert_type,
            "severity": r.severity,
            "message": r.message,
            "fwi": r.fwi,
            "delivered": r.delivered,
            "channel": r.channel,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def record_simulation_run(
    session: Session,
    simulation_id: str,
    simulation_type: str,
    scenario: str,
    grid_points: int,
    duration_seconds: float,
    summary_json: Optional[str] = None,
    status: str = "completed",
) -> SimulationRun:
    """Record a completed simulation run."""
    run = SimulationRun(
        simulation_id=simulation_id,
        simulation_type=simulation_type,
        scenario=scenario,
        status=status,
        grid_points=grid_points,
        duration_seconds=duration_seconds,
        summary_json=summary_json,
    )
    session.add(run)
    return run


def _serialize_monitor(r: MonitoredAddress) -> Dict[str, Any]:
    return {
        "id": r.id,
        "label": r.label,
        "address": r.address,
        "latitude": r.latitude,
        "longitude": r.longitude,
        "wildfire_radius_miles": r.wildfire_radius_miles,
        "red_flag_radius_miles": r.red_flag_radius_miles,
        "smoke_radius_miles": r.smoke_radius_miles,
        "heat_flood_radius_miles": r.heat_flood_radius_miles,
        "aqi_threshold": r.aqi_threshold,
        "min_fire_risk": r.min_fire_risk,
        "enabled": r.enabled,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def create_monitored_address(
    session: Session,
    *,
    label: str,
    address: str,
    latitude: float,
    longitude: float,
    wildfire_radius_miles: float = 25.0,
    red_flag_radius_miles: float = 35.0,
    smoke_radius_miles: float = 50.0,
    heat_flood_radius_miles: float = 30.0,
    aqi_threshold: float = 100.0,
    min_fire_risk: str = "very_high",
    enabled: bool = True,
) -> Dict[str, Any]:
    """Create and persist a new monitored alert address."""
    rec = MonitoredAddress(
        label=label,
        address=address,
        latitude=latitude,
        longitude=longitude,
        wildfire_radius_miles=wildfire_radius_miles,
        red_flag_radius_miles=red_flag_radius_miles,
        smoke_radius_miles=smoke_radius_miles,
        heat_flood_radius_miles=heat_flood_radius_miles,
        aqi_threshold=aqi_threshold,
        min_fire_risk=min_fire_risk,
        enabled=enabled,
    )
    session.add(rec)
    session.flush()
    return _serialize_monitor(rec)


def list_monitored_addresses(session: Session) -> List[Dict[str, Any]]:
    """Return all saved monitored addresses ordered by creation time."""
    stmt = select(MonitoredAddress).order_by(MonitoredAddress.id)
    rows = session.execute(stmt).scalars().all()
    return [_serialize_monitor(r) for r in rows]


def get_monitored_address(session: Session, monitor_id: int) -> Optional[Dict[str, Any]]:
    """Fetch a single monitored address by ID."""
    rec = session.get(MonitoredAddress, monitor_id)
    return _serialize_monitor(rec) if rec is not None else None


def update_monitored_address(
    session: Session, monitor_id: int, updates: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Update user preferences (radii, thresholds, label, enabled) for a monitored address."""
    rec = session.get(MonitoredAddress, monitor_id)
    if rec is None:
        return None
    allowed = {
        "label",
        "address",
        "latitude",
        "longitude",
        "wildfire_radius_miles",
        "red_flag_radius_miles",
        "smoke_radius_miles",
        "heat_flood_radius_miles",
        "aqi_threshold",
        "min_fire_risk",
        "enabled",
    }
    for key, val in updates.items():
        if key in allowed and val is not None:
            setattr(rec, key, val)
    rec.updated_at = datetime.utcnow()
    session.flush()
    return _serialize_monitor(rec)


def delete_monitored_address(session: Session, monitor_id: int) -> bool:
    """Delete a monitored address by ID."""
    rec = session.get(MonitoredAddress, monitor_id)
    if rec is None:
        return False
    session.execute(delete(MonitorDelivery).where(MonitorDelivery.monitor_id == monitor_id))
    session.delete(rec)
    session.flush()
    return True
