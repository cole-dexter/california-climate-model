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


def split_california_into_tiles(
    rows: int = 4, cols: int = 4, bounds: Dict[str, float] = None
) -> List[Dict[str, Any]]:
    """
    Partition California's bounding box into a rows x cols grid of spatial tiles
    for parallel distributed execution across homelab Celery worker nodes.
    """
    b = bounds or {"north": 42.0, "south": 32.5, "east": -114.1, "west": -124.5}
    lat_step = (b["north"] - b["south"]) / max(rows, 1)
    lon_step = (b["east"] - b["west"]) / max(cols, 1)

    tiles: List[Dict[str, Any]] = []
    tile_id = 0
    for r in range(rows):
        for c in range(cols):
            tiles.append({
                "tile_id": tile_id,
                "south": round(b["south"] + r * lat_step, 4),
                "north": round(b["south"] + (r + 1) * lat_step, 4),
                "west": round(b["west"] + c * lon_step, 4),
                "east": round(b["west"] + (c + 1) * lon_step, 4),
            })
            tile_id += 1
    return tiles


@celery_app.task(bind=True, name="src.workers.climate_worker.simulate_tile")
def simulate_tile(
    self,
    tile: Dict[str, Any],
    start_time: str,
    resolution: float = 0.25,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Simulate weather + fire danger across a single spatial tile on a worker node."""
    import numpy as np
    from ..fire_risk.fire_indices import evaluate_fire_weather_indices

    t0 = time.perf_counter()
    engine = WeatherSimulationEngine(seed=42 + int(tile.get("tile_id", 0)))
    dt = datetime.fromisoformat(start_time)

    lats = np.arange(tile["south"], tile["north"], resolution)
    lons = np.arange(tile["west"], tile["east"], resolution)
    points_out: List[Dict[str, Any]] = []

    for lat in lats:
        for lon in lons:
            lat_f, lon_f = round(float(lat), 4), round(float(lon), 4)
            if not engine.geography.is_in_california(lat_f, lon_f):
                continue
            elev = engine._estimate_elevation(lat_f, lon_f)
            pt = GeographicPoint(lat_f, lon_f, elev)
            zone = engine.determine_climate_zone(pt)
            cond = engine.simulate_weather_conditions(pt, dt, climate_zone=zone, scenario=scenario)
            fwi = evaluate_fire_weather_indices(cond, month=dt.month)
            points_out.append({
                "lat": lat_f,
                "lon": lon_f,
                "elevation_m": round(elev, 1),
                "climate_zone": zone,
                "temperature_c": cond.temperature,
                "humidity_pct": cond.humidity,
                "wind_speed_ms": cond.wind_speed,
                "fwi": fwi.fwi,
                "red_flag": fwi.red_flag_warning,
            })

    return {
        "tile_id": tile.get("tile_id", 0),
        "points_processed": len(points_out),
        "duration_seconds": round(time.perf_counter() - t0, 3),
        "max_fwi": max((p["fwi"] for p in points_out), default=0.0),
        "red_flag_points": sum(1 for p in points_out if p["red_flag"]),
        "points": points_out,
    }


@celery_app.task(name="src.workers.climate_worker.merge_tile_results")
def merge_tile_results(
    tile_results: List[Dict[str, Any]],
    simulation_id: str,
    scenario: str = "baseline",
) -> Dict[str, Any]:
    """Celery chord callback: stitch parallel tile results and persist run summary."""
    import json
    from ..db.database import init_db, get_session, record_simulation_run

    all_points: List[Dict[str, Any]] = []
    total_worker_sec = 0.0
    max_fwi = 0.0
    red_flag_pts = 0

    for tr in tile_results:
        all_points.extend(tr.get("points", []))
        total_worker_sec += tr.get("duration_seconds", 0.0)
        max_fwi = max(max_fwi, tr.get("max_fwi", 0.0))
        red_flag_pts += tr.get("red_flag_points", 0)

    summary = {
        "simulation_id": simulation_id,
        "scenario": scenario,
        "tiles_completed": len(tile_results),
        "total_points": len(all_points),
        "max_fwi": round(max_fwi, 2),
        "red_flag_points": red_flag_pts,
        "cumulative_worker_seconds": round(total_worker_sec, 3),
        "completed_at": datetime.utcnow().isoformat(),
    }

    init_db()
    with get_session() as session:
        record_simulation_run(
            session,
            simulation_id=simulation_id,
            simulation_type="distributed_tiled",
            scenario=scenario,
            grid_points=len(all_points),
            duration_seconds=round(total_worker_sec, 3),
            summary_json=json.dumps(summary),
        )

    summary["points"] = all_points
    return summary


def dispatch_tiled_simulation_chord(
    simulation_id: str,
    start_time: str,
    resolution: float = 0.25,
    scenario: str = "baseline",
    tile_rows: int = 4,
    tile_cols: int = 4,
):
    """Fan out California spatial tiles across Celery workers using a Celery chord."""
    from celery import chord

    tiles = split_california_into_tiles(rows=tile_rows, cols=tile_cols)
    header = [simulate_tile.s(tile, start_time, resolution, scenario) for tile in tiles]
    callback = merge_tile_results.s(simulation_id=simulation_id, scenario=scenario)
    return chord(header)(callback)

