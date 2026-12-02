"""
Celery worker for meteorological data ingestion, station validation, and dataset export.
"""

import time
from datetime import datetime
from typing import Dict, Any, List

from .celery_app import celery_app
from ..climate.weather_engine import WeatherSimulationEngine
from ..climate.models import GeographicPoint
from ..utils.logging import ClimateModelLogger


@celery_app.task(bind=True, name="src.workers.data_worker.validate_station_network")
def validate_station_network(self) -> Dict[str, Any]:
    """
    Validate all configured California weather stations against the analytical DEM
    and NOAA climate zone classifier.
    """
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
    """
    Generate a statewide snapshot of weather and fire risk metrics across the
    California grid for downstream analytics or storage.
    """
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
