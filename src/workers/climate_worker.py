"""
Celery worker for distributed climate simulation tasks.
"""

import time
import traceback
from datetime import datetime, timedelta
from typing import Dict, Any, List

from .celery_app import celery_app
from ..climate.weather_engine import WeatherSimulationEngine
from ..climate.models import GeographicPoint
from ..utils.logging import ClimateModelLogger


def validate_simulation_params(parameters: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validate simulation parameters in-process (callable from both API and Celery).
    """
    errors: List[str] = []
    warnings: List[str] = []

    for param in ("start_time", "duration_days"):
        if param not in parameters:
            errors.append(f"Missing required parameter: {param}")

    if "start_time" in parameters:
        try:
            start_dt = datetime.fromisoformat(parameters["start_time"])
            if start_dt < datetime.now() - timedelta(days=3650):
                warnings.append("Start time is more than 10 years in the past")
            if start_dt > datetime.now() + timedelta(days=36500):
                warnings.append("Start time is more than 100 years in the future")
        except ValueError:
            errors.append("Invalid start_time format (use ISO 8601 format)")

    if "duration_days" in parameters:
        duration = parameters["duration_days"]
        if not isinstance(duration, (int, float)) or duration <= 0:
            errors.append("duration_days must be a positive number")
        elif duration > 30:
            warnings.append("Duration longer than 30 days may take significant time")

    if "grid_resolution" in parameters:
        resolution = parameters["grid_resolution"]
        if not isinstance(resolution, (int, float)) or resolution <= 0:
            errors.append("grid_resolution must be a positive number")
        elif resolution < 0.05:
            warnings.append("Very fine grid resolution may increase memory usage")
        elif resolution > 1.0:
            warnings.append("Coarse grid resolution may reduce spatial accuracy")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "parameters": parameters,
    }


def _simulate_point_weather(
    weather_engine: WeatherSimulationEngine,
    point_data: Dict[str, Any],
    start_time: str,
    duration_hours: int,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Internal helper to run weather forecast for a single point."""
    point = GeographicPoint(
        latitude=point_data["lat"],
        longitude=point_data["lon"],
        elevation=point_data.get("elevation", 0.0),
    )
    start_dt = datetime.fromisoformat(start_time)
    forecast = weather_engine.generate_weather_forecast(
        point, start_dt, duration_hours, timestep_hours=1, scenario=scenario
    )
    return {
        "location": {
            "lat": point.latitude,
            "lon": point.longitude,
            "elevation": point.elevation,
        },
        "climate_zone": forecast.climate_zone,
        "scenario": forecast.scenario,
        "start_time": forecast.start_time.isoformat(),
        "end_time": forecast.end_time.isoformat(),
        "timestep_hours": forecast.timestep.total_seconds() / 3600.0,
        "conditions": [
            {
                "temperature": c.temperature,
                "humidity": c.humidity,
                "pressure": c.pressure,
                "wind_speed": c.wind_speed,
                "wind_direction": c.wind_direction,
                "precipitation": c.precipitation,
                "cloud_cover": c.cloud_cover,
                "visibility": c.visibility,
                "uv_index": c.uv_index,
                "dew_point": round(c.dew_point, 2),
                "heat_index": round(c.heat_index, 2),
                "wind_chill": round(c.wind_chill, 2),
                "vpd_kpa": round(c.vpd_kpa, 3),
                "weather_condition": c.weather_condition.value,
            }
            for c in forecast.conditions
        ],
    }


@celery_app.task(bind=True, name="src.workers.climate_worker.simulate_weather")
def simulate_weather(
    self,
    point_data: Dict[str, Any],
    start_time: str,
    duration_hours: int = 24,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Simulate weather conditions for a specific geographic point."""
    logger = ClimateModelLogger("climate_worker")
    t0 = time.perf_counter()

    try:
        self.update_state(state="PROGRESS", meta={"status": "Running weather simulation..."})
        weather_engine = WeatherSimulationEngine()
        result = _simulate_point_weather(weather_engine, point_data, start_time, duration_hours, scenario)

        elapsed = round(time.perf_counter() - t0, 3)
        logger.log_simulation_complete(
            f"weather_{point_data['lat']}_{point_data['lon']}",
            elapsed,
            {"conditions_count": len(result["conditions"])},
        )
        return result

    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "point_data": point_data})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(bind=True, name="src.workers.climate_worker.run_climate_simulation")
def run_climate_simulation(
    self,
    simulation_id: str,
    start_time: str,
    duration_days: int = 7,
    grid_resolution: float = 0.25,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Run a complete climate simulation across California."""
    logger = ClimateModelLogger("climate_worker")
    t0 = time.perf_counter()

    try:
        self.update_state(state="PROGRESS", meta={"status": "Creating climate grid..."})
        start_dt = datetime.fromisoformat(start_time)
        weather_engine = WeatherSimulationEngine()

        simulation = weather_engine.run_climate_simulation(
            simulation_id, start_dt, duration_days, grid_resolution, scenario=scenario
        )

        result = {
            "simulation_id": simulation.simulation_id,
            "scenario": scenario,
            "start_time": simulation.start_time.isoformat(),
            "end_time": simulation.end_time.isoformat(),
            "grid": {
                "resolution": simulation.grid.resolution,
                "bounds": simulation.grid.bounds,
                "point_count": len(simulation.grid.points),
            },
            "weather_forecasts": [
                {
                    "location": {
                        "lat": f.location.latitude,
                        "lon": f.location.longitude,
                        "elevation": f.location.elevation,
                    },
                    "climate_zone": f.climate_zone,
                    "start_time": f.start_time.isoformat(),
                    "end_time": f.end_time.isoformat(),
                    "condition_count": len(f.conditions),
                }
                for f in simulation.weather_forecasts[:25]
            ],
            "metadata": simulation.metadata,
        }

        elapsed = round(time.perf_counter() - t0, 3)
        logger.log_simulation_complete(
            simulation_id,
            elapsed,
            {"grid_points": len(simulation.grid.points), "forecasts": len(simulation.weather_forecasts)},
        )
        return result

    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "simulation_id": simulation_id})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(bind=True, name="src.workers.climate_worker.batch_weather_simulation")
def batch_weather_simulation(
    self,
    points_data: List[Dict[str, Any]],
    start_time: str,
    duration_hours: int = 24,
    scenario: str = "baseline",
) -> List[Dict[str, Any]]:
    """Run weather simulation for multiple points in batch without nested .get() deadlocks."""
    logger = ClimateModelLogger("climate_worker")
    t0 = time.perf_counter()
    results: List[Dict[str, Any]] = []

    try:
        weather_engine = WeatherSimulationEngine()
        total_points = len(points_data)

        for i, point_data in enumerate(points_data):
            self.update_state(
                state="PROGRESS",
                meta={
                    "status": f"Processing point {i + 1}/{total_points}",
                    "progress": round((i / max(total_points, 1)) * 100.0, 1),
                },
            )
            results.append(
                _simulate_point_weather(weather_engine, point_data, start_time, duration_hours, scenario)
            )

        elapsed = round(time.perf_counter() - t0, 3)
        logger.log_simulation_complete(
            f"batch_weather_{total_points}_points", elapsed, {"points_processed": len(results)}
        )
        return results

    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "points_count": len(points_data)})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(name="src.workers.climate_worker.update_daily_climate_data")
def update_daily_climate_data() -> Dict[str, Any]:
    """Periodic task to refresh daily California station climate snapshots."""
    logger = ClimateModelLogger("climate_worker")
    engine = WeatherSimulationEngine()
    stations = engine.load_weather_stations()
    logger.log_data_ingestion("daily_climate_update", len(stations), 0)
    return {
        "status": "success",
        "message": "Daily climate data update completed",
        "stations_refreshed": len(stations),
        "timestamp": datetime.now().isoformat(),
    }


@celery_app.task(bind=True, name="src.workers.climate_worker.validate_simulation_parameters")
def validate_simulation_parameters(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
    """Celery task wrapper for simulation parameter validation."""
    return validate_simulation_params(parameters)
