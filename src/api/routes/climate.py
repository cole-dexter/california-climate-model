"""
Climate simulation, atmospheric diagnostics, and weather forecast API endpoints.
"""

from datetime import datetime
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, HTTPException, BackgroundTasks, Path, Query
from pydantic import BaseModel, Field

from ...climate.weather_engine import WeatherSimulationEngine
from ...climate.geography import CaliforniaClimateZones
from ...climate.models import GeographicPoint, ClimateScenario
from ...workers.climate_worker import (
    simulate_weather,
    run_climate_simulation,
    batch_weather_simulation,
    validate_simulation_params,
)
from ...utils.logging import ClimateModelLogger

router = APIRouter()
logger = ClimateModelLogger("climate_api")
_weather_engine = WeatherSimulationEngine()


class WeatherSimulationRequest(BaseModel):
    """Request model for async weather simulation."""

    latitude: float = Field(..., ge=-90, le=90, description="Latitude in degrees")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in degrees")
    elevation: float = Field(default=0.0, description="Elevation in meters (0 = auto DEM)")
    start_time: str = Field(..., description="Start time in ISO 8601 format")
    duration_hours: int = Field(default=24, ge=1, le=168, description="Duration in hours")
    scenario: str = Field(default="baseline", description="Climate or weather scenario ID")


class ClimateSimulationRequest(BaseModel):
    """Request model for async statewide climate simulation."""

    simulation_id: str = Field(..., description="Unique simulation identifier")
    start_time: str = Field(..., description="Start time in ISO 8601 format")
    duration_days: int = Field(default=7, ge=1, le=30, description="Duration in days")
    grid_resolution: float = Field(default=0.25, ge=0.05, le=1.0, description="Grid resolution in degrees")
    scenario: str = Field(default="baseline", description="Climate or weather scenario ID")


class BatchWeatherRequest(BaseModel):
    """Request model for batch weather simulation."""

    points: List[Dict[str, Any]] = Field(..., description="List of geographic points")
    start_time: str = Field(..., description="Start time in ISO 8601 format")
    duration_hours: int = Field(default=24, ge=1, le=168, description="Duration in hours")
    scenario: str = Field(default="baseline", description="Climate or weather scenario ID")


@router.post("/simulate-weather")
async def simulate_weather_endpoint(
    request: WeatherSimulationRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue an asynchronous weather simulation task for a specific location."""
    try:
        point_data = {
            "lat": request.latitude,
            "lon": request.longitude,
            "elevation": request.elevation,
        }
        task = simulate_weather.delay(
            point_data,
            request.start_time,
            request.duration_hours,
            request.scenario,
        )
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Weather simulation task started",
            "scenario": request.scenario,
        }
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start weather simulation: {exc}")


@router.post("/simulate-climate")
async def simulate_climate_endpoint(
    request: ClimateSimulationRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue a complete asynchronous climate simulation across California."""
    try:
        validation = validate_simulation_params(request.model_dump())
        if not validation["valid"]:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid parameters: {validation['errors']}",
            )
        task = run_climate_simulation.delay(
            request.simulation_id,
            request.start_time,
            request.duration_days,
            request.grid_resolution,
            request.scenario,
        )
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Climate simulation task started",
            "simulation_id": request.simulation_id,
            "scenario": request.scenario,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start climate simulation: {exc}")


@router.post("/simulate-weather-batch")
async def simulate_weather_batch_endpoint(
    request: BatchWeatherRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue weather simulation for multiple locations in batch."""
    try:
        if len(request.points) > 100:
            raise HTTPException(
                status_code=400,
                detail="Maximum 100 points allowed per batch request",
            )
        task = batch_weather_simulation.delay(
            request.points,
            request.start_time,
            request.duration_hours,
            request.scenario,
        )
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Batch weather simulation task started",
            "points_count": len(request.points),
            "scenario": request.scenario,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start batch simulation: {exc}")


@router.get("/current/{latitude}/{longitude}")
async def get_current_diagnostics(
    latitude: float = Path(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Path(..., ge=-180, le=180, description="Longitude in degrees"),
    elevation: float = Query(default=0.0, description="Elevation in meters (0 = auto California DEM)"),
    timestamp: Optional[str] = Query(default=None, description="ISO 8601 timestamp (defaults to now)"),
    scenario: str = Query(default=ClimateScenario.BASELINE.value, description="Weather or CMIP6 scenario"),
) -> Dict[str, Any]:
    """
    Get a comprehensive real-time atmospheric physics diagnostic snapshot
    (surface weather, VPD, wet-bulb, potential temperature, LCL, solar radiation,
    FAO-56 evapotranspiration, surface heat flux, and DEM topography).
    """
    try:
        dt = datetime.fromisoformat(timestamp) if timestamp else datetime.now()
        point = GeographicPoint(latitude, longitude, elevation)
        return _weather_engine.get_point_diagnostics(point, dt, scenario=scenario)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.log_error(exc, {"latitude": latitude, "longitude": longitude})
        raise HTTPException(status_code=500, detail=f"Failed to compute diagnostics: {exc}")


@router.get("/forecast/{latitude}/{longitude}")
async def get_weather_forecast(
    latitude: float = Path(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Path(..., ge=-180, le=180, description="Longitude in degrees"),
    elevation: float = Query(default=0.0, description="Elevation in meters (0 = auto California DEM)"),
    hours: int = Query(default=24, ge=1, le=168, description="Forecast duration in hours"),
    scenario: str = Query(default=ClimateScenario.BASELINE.value, description="Weather or CMIP6 scenario"),
    seed: Optional[int] = Query(default=None, description="Optional RNG seed for reproducibility"),
) -> Dict[str, Any]:
    """Generate an immediate, temporally coherent hourly weather forecast for any location."""
    try:
        elev = (
            elevation
            if elevation != 0.0
            else _weather_engine._estimate_elevation(latitude, longitude)
        )
        point = GeographicPoint(latitude, longitude, elev)
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        forecast = _weather_engine.generate_weather_forecast(
            point, now, hours, timestep_hours=1, scenario=scenario, seed=seed
        )

        conditions = []
        for i, cond in enumerate(forecast.conditions):
            conditions.append({
                "hour": i,
                "temperature": round(cond.temperature, 2),
                "humidity": round(cond.humidity, 1),
                "pressure": round(cond.pressure, 1),
                "wind_speed": round(cond.wind_speed, 2),
                "wind_direction": round(cond.wind_direction, 1),
                "precipitation": round(cond.precipitation, 2),
                "cloud_cover": round(cond.cloud_cover, 1),
                "visibility": round(cond.visibility, 1),
                "uv_index": round(cond.uv_index, 1),
                "dew_point": round(cond.dew_point, 2),
                "heat_index": round(cond.heat_index, 2),
                "vpd_kpa": round(cond.vpd_kpa, 3),
                "weather_condition": cond.weather_condition.value,
            })

        return {
            "location": {
                "latitude": latitude,
                "longitude": longitude,
                "elevation": round(elev, 1),
                "climate_zone": forecast.climate_zone,
            },
            "scenario": scenario,
            "forecast_hours": hours,
            "generated_at": now.isoformat(),
            "conditions": conditions,
        }
    except Exception as exc:
        logger.log_error(exc, {"latitude": latitude, "longitude": longitude, "hours": hours})
        raise HTTPException(status_code=500, detail=f"Failed to generate forecast: {exc}")


@router.get("/climate-zones")
async def get_climate_zones() -> Dict[str, Any]:
    """Get NOAA-calibrated definitions for all 8 California climate zones."""
    return {
        "climate_zones": CaliforniaClimateZones.ZONES,
        "total_zones": len(CaliforniaClimateZones.ZONES),
        "description": "California climate zones calibrated to NOAA 1991-2020 normals",
    }


@router.get("/stations")
async def get_weather_stations() -> Dict[str, Any]:
    """Get calibrated California NOAA weather station network and 1991-2020 normals."""
    stations = _weather_engine.load_weather_stations()
    return {
        "stations": stations,
        "total_stations": len(stations),
    }


@router.get("/scenarios")
async def get_scenarios() -> Dict[str, Any]:
    """List all supported synoptic weather events and CMIP6 climate projection scenarios."""
    return {
        "scenarios": _weather_engine.get_scenarios(),
        "description": "California extreme weather and CMIP6 projection scenarios",
    }


@router.get("/statewide-snapshot")
async def get_statewide_snapshot(
    resolution: float = Query(default=0.5, ge=0.2, le=1.0, description="Grid spacing in degrees"),
    scenario: str = Query(default=ClimateScenario.BASELINE.value, description="Weather or CMIP6 scenario"),
    month: Optional[int] = Query(default=None, ge=1, le=12, description="Optional month override (1-12)"),
) -> Dict[str, Any]:
    """Generate an immediate California-masked spatial grid snapshot of surface weather."""
    now = datetime.now().replace(hour=14, minute=0, second=0, microsecond=0)
    if month is not None:
        now = now.replace(month=month, day=15)

    engine = WeatherSimulationEngine(seed=42)
    grid = engine.create_california_grid(resolution=resolution, mask_to_state=True)
    points_out = []
    for pt in grid.points:
        zone = engine.determine_climate_zone(pt)
        cond = engine.simulate_weather_conditions(pt, now, climate_zone=zone, scenario=scenario)
        points_out.append({
            "lat": pt.latitude,
            "lon": pt.longitude,
            "elevation_m": round(pt.elevation, 1),
            "climate_zone": zone,
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "wind_speed_ms": cond.wind_speed,
            "vpd_kpa": round(cond.vpd_kpa, 3),
            "weather_condition": cond.weather_condition.value,
        })

    return {
        "timestamp": now.isoformat(),
        "scenario": scenario,
        "resolution": resolution,
        "total_points": len(points_out),
        "points": points_out,
    }


@router.get("/grid-info")
async def get_grid_info(
    resolution: float = Query(default=0.25, ge=0.05, le=1.0, description="Grid resolution in degrees"),
) -> Dict[str, Any]:
    """Get metadata about the California-masked climate simulation grid."""
    grid = _weather_engine.create_california_grid(resolution, mask_to_state=True)
    return {
        "resolution": resolution,
        "bounds": grid.bounds,
        "total_points": len(grid.points),
        "masked_to_california": True,
        "estimated_memory_mb": round(len(grid.points) * 0.08, 2),
    }


@router.get("/replays")
async def get_historical_replays() -> Dict[str, Any]:
    """List documented historical California extreme weather & wildfire event replays."""
    from ...climate.replays import list_historical_replays

    replays = list_historical_replays()
    return {"total_replays": len(replays), "replays": replays}


@router.get("/replays/{event_id}")
async def run_historical_replay_endpoint(
    event_id: str = Path(..., description="Historical event ID (e.g. camp_fire_2018, woolsey_fire_2018)"),
) -> Dict[str, Any]:
    """Replay a documented California extreme weather/fire event hour-by-hour."""
    from ...climate.replays import run_historical_replay

    try:
        return run_historical_replay(event_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class TiledSimulationRequest(BaseModel):
    """Request model for parallel Celery chord tiled statewide simulation."""

    simulation_id: str = Field(..., description="Unique simulation identifier")
    start_time: str = Field(..., description="ISO 8601 timestamp")
    resolution: float = Field(default=0.2, ge=0.05, le=1.0)
    scenario: str = Field(default="baseline")
    tile_rows: int = Field(default=4, ge=1, le=8)
    tile_cols: int = Field(default=4, ge=1, le=8)


@router.post("/simulate-tiled")
async def simulate_tiled_endpoint(request: TiledSimulationRequest) -> Dict[str, Any]:
    """
    Fan out a statewide California simulation across multiple Celery worker nodes
    in parallel using a Celery chord (ideal for multi-node Proxmox/k3s homelabs).
    """
    from ...workers.climate_worker import dispatch_tiled_simulation_chord

    try:
        async_res = dispatch_tiled_simulation_chord(
            simulation_id=request.simulation_id,
            start_time=request.start_time,
            resolution=request.resolution,
            scenario=request.scenario,
            tile_rows=request.tile_rows,
            tile_cols=request.tile_cols,
        )
        return {
            "task_id": async_res.id,
            "simulation_id": request.simulation_id,
            "tiles": request.tile_rows * request.tile_cols,
            "scenario": request.scenario,
            "status": "dispatched",
        }
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to dispatch tiled simulation: {exc}")


@router.get("/compare-scenarios/{latitude}/{longitude}")
async def compare_scenarios_endpoint(
    latitude: float = Path(..., ge=-90, le=90),
    longitude: float = Path(..., ge=-180, le=180),
    month: int = Query(default=10, ge=1, le=12),
    days_since_rain: int = Query(default=30, ge=0, le=180),
) -> Dict[str, Any]:
    """Compare Baseline, Santa Ana, Heat Dome, and CMIP6 projections side-by-side."""
    from ...fire_risk.fire_indices import evaluate_fire_weather_indices

    dt = datetime.now().replace(month=month, day=15, hour=15, minute=0, second=0, microsecond=0)
    elev = _weather_engine._estimate_elevation(latitude, longitude)
    pt = GeographicPoint(latitude, longitude, elev)
    zone = _weather_engine.determine_climate_zone(pt)

    engine = WeatherSimulationEngine(seed=42)
    targets = [
        ("baseline", "Baseline Normal"),
        ("santa_ana", "Santa Ana"),
        ("heat_dome", "Heat Dome"),
        ("ssp2_45_2050", "SSP2-4.5 (2050)"),
        ("ssp5_85_2100", "SSP5-8.5 (2100)"),
    ]
    rows = []
    for scen_id, label in targets:
        cond = engine.simulate_weather_conditions(pt, dt, climate_zone=zone, scenario=scen_id)
        fwi = evaluate_fire_weather_indices(cond, month=month, days_since_rain=days_since_rain)
        rows.append({
            "scenario": scen_id,
            "label": label,
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "wind_speed_ms": cond.wind_speed,
            "vpd_kpa": round(cond.vpd_kpa, 2),
            "fwi": fwi.fwi,
            "fosberg_ffwi": fwi.fosberg_ffwi,
            "red_flag_warning": fwi.red_flag_warning,
        })

    return {
        "location": {"latitude": latitude, "longitude": longitude, "elevation_m": round(elev, 1), "climate_zone": zone},
        "month": month,
        "comparisons": rows,
    }


@router.get("/elevation-profile/{latitude}/{longitude}")
async def get_elevation_profile(
    latitude: float = Path(..., ge=-90, le=90),
    longitude: float = Path(..., ge=-180, le=180),
    bearing_deg: float = Query(default=225.0, ge=0, le=360, description="Downwind bearing in degrees"),
    distance_km: float = Query(default=12.0, ge=1.0, le=50.0, description="Profile distance in km"),
    steps: int = Query(default=24, ge=6, le=60),
) -> Dict[str, Any]:
    """Sample a downwind California DEM elevation & local slope cross-section along a bearing."""
    import math
    from ...climate.geography import CaliforniaGeography

    rad = math.radians(bearing_deg)
    sin_b, cos_b = math.sin(rad), math.cos(rad)
    m_per_lat = 111320.0
    m_per_lon = 111320.0 * max(math.cos(math.radians(latitude)), 0.1)

    profile = []
    for i in range(steps + 1):
        d_km = (distance_km * i) / steps
        d_m = d_km * 1000.0
        lat_i = latitude + (d_m * cos_b) / m_per_lat
        lon_i = longitude + (d_m * sin_b) / m_per_lon
        elev_i = CaliforniaGeography.estimate_elevation(lat_i, lon_i)
        veg_i = CaliforniaGeography.determine_vegetation_type(GeographicPoint(lat_i, lon_i, elev_i))
        profile.append({
            "distance_km": round(d_km, 2),
            "latitude": round(lat_i, 5),
            "longitude": round(lon_i, 5),
            "elevation_m": round(elev_i, 1),
            "vegetation_type": veg_i,
        })

    return {
        "origin": {"latitude": latitude, "longitude": longitude},
        "bearing_deg": bearing_deg,
        "distance_km": distance_km,
        "profile": profile,
    }



