"""
Celery worker for live NOAA/NWS data ingestion, stateful daily FWI tracking,
homelab webhook alerting, station validation, and statewide snapshot export.
"""

import time
from datetime import datetime, timezone
from typing import Dict, Any, List

from .celery_app import celery_app
from ..climate.weather_engine import WeatherSimulationEngine
from ..climate.models import GeographicPoint
from ..data_ingestion.live_feeds import PACIFIC, fetch_nws_station_observation
from ..db.database import (
    init_db,
    get_session,
    save_station_observation,
    update_daily_fwi_state,
    record_alert_event,
)
from ..utils.alerts import should_trigger_alert, dispatch_homelab_alert
from ..utils.logging import ClimateModelLogger
from ..utils.metrics import metrics as prom_metrics


@celery_app.task(bind=True, name="src.workers.data_worker.ingest_live_noaa_observations")
def ingest_live_noaa_observations(self) -> Dict[str, Any]:
    """
    Periodic task: fetch live NOAA/NWS METAR observations for all California
    stations, persist to PostgreSQL/SQLite, advance stateful day-over-day
    Canadian FWI codes, and fire homelab webhooks on Red Flag / Extreme risk.
    """
    logger = ClimateModelLogger("data_worker")
    t0 = time.perf_counter()
    init_db()

    engine = WeatherSimulationEngine()
    stations = engine.load_weather_stations()
    now = datetime.now(timezone.utc)

    live_count = 0
    unavailable_count = 0
    alerts_triggered = 0
    max_fwi = 0.0
    station_summaries: List[Dict[str, Any]] = []

    with get_session() as session:
        for st in stations:
            sid = st["station_id"]
            obs = fetch_nws_station_observation(sid)
            if obs is None or obs["status"] != "live":
                unavailable_count += 1
                station_summaries.append({"station_id": sid, "status": obs["status"] if obs else "unavailable", "fwi": None})
                continue
            conditions = obs["conditions"]
            source = "noaa_nws"
            observed = datetime.fromisoformat(obs["observed_at"])
            desc = obs.get("text_description", "")
            live_count += 1

            save_station_observation(
                session=session,
                station_id=sid,
                latitude=st["latitude"],
                longitude=st["longitude"],
                elevation_m=st.get("elevation", 0.0),
                conditions=conditions,
                observed_at=observed.astimezone(timezone.utc).replace(tzinfo=None),
                source=source,
                description=desc,
            )

            fwi_row = update_daily_fwi_state(session, sid, conditions, obs_date=observed.astimezone(PACIFIC).date())
            max_fwi = max(max_fwi, fwi_row.fwi)

            if should_trigger_alert(fwi_row.risk_level, fwi_row.red_flag_warning):
                alerts_triggered += 1
                title = (
                    f"Modeled critical fire weather at {st['name']} ({sid})"
                    if fwi_row.red_flag_warning
                    else f"{fwi_row.risk_level.upper()} Fire Risk: {st['name']} ({sid})"
                )
                msg = (
                    f"Temp: {conditions.temperature}°C | RH: {conditions.humidity}% | "
                    f"Wind: {conditions.wind_speed} m/s | FWI: {fwi_row.fwi} | FFWI: {fwi_row.fosberg_ffwi}"
                )
                delivery = dispatch_homelab_alert(
                    title=title,
                    message=msg,
                    severity=fwi_row.risk_level,
                    metadata={"station_id": sid, "fwi": fwi_row.fwi, "ffwi": fwi_row.fosberg_ffwi},
                )
                delivered = any(d.get("delivered") for d in delivery)
                channel = ",".join(d["channel"] for d in delivery) if delivery else "none"
                record_alert_event(
                    session,
                    station_id=sid,
                    alert_type="critical_fire_weather" if fwi_row.red_flag_warning else "high_fire_risk",
                    severity=fwi_row.risk_level,
                    message=msg,
                    fwi=fwi_row.fwi,
                    delivered=delivered,
                    channel=channel,
                )

            station_summaries.append({
                "station_id": sid,
                "source": source,
                "fwi": fwi_row.fwi,
                "risk_level": fwi_row.risk_level,
                "critical_fire_weather": fwi_row.red_flag_warning,
                "status": "live",
                "observed_at": observed.isoformat(),
            })

    elapsed = round(time.perf_counter() - t0, 3)
    if live_count:
        prom_metrics.update_model_accuracy("statewide_max_fwi", max_fwi)
    logger.log_data_ingestion("noaa_live_observations", live_count, unavailable_count)

    return {
        "status": "unavailable" if not live_count else "partial" if unavailable_count else "success",
        "live_stations": live_count,
        "fallback_stations": 0,
        "unavailable_stations": unavailable_count,
        "alerts_triggered": alerts_triggered,
        "statewide_max_fwi": round(max_fwi, 2) if live_count else None,
        "duration_seconds": elapsed,
        "stations": station_summaries,
        "timestamp": now.isoformat(),
    }


@celery_app.task(bind=True, name="src.workers.data_worker.validate_station_network")
def validate_station_network(self) -> Dict[str, Any]:
    """Validate all configured California weather stations against the DEM and zone classifier."""
    logger = ClimateModelLogger("data_worker")
    t0 = time.perf_counter()

    engine = WeatherSimulationEngine(seed=42)
    stations = engine.load_weather_stations()
    validated: List[Dict[str, Any]] = []
    errors = 0

    for st in stations:
        try:
            pt = GeographicPoint(st["latitude"], st["longitude"], st.get("elevation", 0.0))
            in_ca = engine.geography.is_in_california(pt.latitude, pt.longitude)
            detected_zone = engine.determine_climate_zone(pt)
            validated.append({
                "station_id": st["station_id"],
                "name": st["name"],
                "in_california": in_ca,
                "expected_zone": st.get("climate_zone"),
                "detected_zone": detected_zone,
                "zone_match": detected_zone == st.get("climate_zone"),
            })
        except Exception:
            errors += 1

    elapsed = round(time.perf_counter() - t0, 3)
    logger.log_data_ingestion("station_network_validation", len(validated), errors)

    return {
        "status": "success",
        "validated_stations": len(validated),
        "errors": errors,
        "duration_seconds": elapsed,
        "results": validated,
        "timestamp": datetime.now().isoformat(),
    }


@celery_app.task(bind=True, name="src.workers.data_worker.export_climate_snapshot")
def export_climate_snapshot(
    self,
    resolution: float = 0.5,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Generate a statewide snapshot of weather metrics across the California grid."""
    logger = ClimateModelLogger("data_worker")
    t0 = time.perf_counter()

    engine = WeatherSimulationEngine(seed=42)
    grid = engine.create_california_grid(resolution=resolution, mask_to_state=True)
    now = datetime.now()

    records = []
    for pt in grid.points:
        cond = engine.simulate_weather_conditions(pt, now, scenario=scenario)
        records.append({
            "lat": pt.latitude,
            "lon": pt.longitude,
            "elevation_m": round(pt.elevation, 1),
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "wind_speed_ms": cond.wind_speed,
            "vpd_kpa": round(cond.vpd_kpa, 3),
        })

    elapsed = round(time.perf_counter() - t0, 3)
    logger.log_data_ingestion("statewide_snapshot", len(records), 0)

    return {
        "status": "success",
        "scenario": scenario,
        "resolution": resolution,
        "total_points": len(records),
        "duration_seconds": elapsed,
        "timestamp": now.isoformat(),
        "sample": records[:25],
    }
