"""
Climate simulation API endpoints.
"""

from fastapi import APIRouter, HTTPException, BackgroundTasks, Query
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from ...workers.climate_worker import (
    simulate_weather, run_climate_simulation, batch_weather_simulation,
    validate_simulation_parameters
)
from ...utils.logging import ClimateModelLogger

router = APIRouter()
logger = ClimateModelLogger("climate_api")


class WeatherSimulationRequest(BaseModel):
    """Request model for weather simulation."""
    latitude: float = Field(..., ge=-90, le=90, description="Latitude in degrees")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in degrees")
    elevation: float = Field(default=0.0, description="Elevation in meters")
    start_time: str = Field(..., description="Start time in ISO format")
    duration_hours: int = Field(default=24, ge=1, le=168, description="Duration in hours")


class ClimateSimulationRequest(BaseModel):
    """Request model for climate simulation."""
    simulation_id: str = Field(..., description="Unique simulation identifier")
    start_time: str = Field(..., description="Start time in ISO format")
    duration_days: int = Field(default=7, ge=1, le=30, description="Duration in days")
    grid_resolution: float = Field(default=0.1, ge=0.01, le=1.0, description="Grid resolution in degrees")


class BatchWeatherRequest(BaseModel):
    """Request model for batch weather simulation."""
    points: List[Dict[str, Any]] = Field(..., description="List of geographic points")
    start_time: str = Field(..., description="Start time in ISO format")
    duration_hours: int = Field(default=24, ge=1, le=168, description="Duration in hours")


@router.post("/simulate-weather")
async def simulate_weather_endpoint(
    request: WeatherSimulationRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Simulate weather conditions for a specific location.
    
    Args:
        request: Weather simulation request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate request
        point_data = {
            "lat": request.latitude,
            "lon": request.longitude,
            "elevation": request.elevation
        }
        
        # Start async task
        task = simulate_weather.delay(
            point_data,
            request.start_time,
            request.duration_hours
        )
        
        logger.logger.info(
            "Weather simulation task started",
            task_id=task.id,
            latitude=request.latitude,
            longitude=request.longitude,
            duration_hours=request.duration_hours
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Weather simulation task started",
            "estimated_duration_minutes": request.duration_hours * 2  # Rough estimate
        }
        
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start weather simulation: {str(e)}")


@router.post("/simulate-climate")
async def simulate_climate_endpoint(
    request: ClimateSimulationRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Run a complete climate simulation for California.
    
    Args:
        request: Climate simulation request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate parameters first
        validation_result = validate_simulation_parameters.delay(request.dict()).get()
        if not validation_result["valid"]:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid parameters: {validation_result['errors']}"
            )
        
        # Start async task
        task = run_climate_simulation.delay(
            request.simulation_id,
            request.start_time,
            request.duration_days,
            request.grid_resolution
        )
        
        logger.logger.info(
            "Climate simulation task started",
            task_id=task.id,
            simulation_id=request.simulation_id,
            duration_days=request.duration_days,
            grid_resolution=request.grid_resolution
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Climate simulation task started",
            "simulation_id": request.simulation_id,
            "estimated_duration_minutes": request.duration_days * 10  # Rough estimate
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start climate simulation: {str(e)}")


@router.post("/simulate-weather-batch")
async def simulate_weather_batch_endpoint(
    request: BatchWeatherRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Run weather simulation for multiple locations in batch.
    
    Args:
        request: Batch weather simulation request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate points
        if len(request.points) > 100:
            raise HTTPException(
                status_code=400,
                detail="Maximum 100 points allowed per batch request"
            )
        
        # Start async task
        task = batch_weather_simulation.delay(
            request.points,
            request.start_time,
            request.duration_hours
        )
        
        logger.logger.info(
            "Batch weather simulation task started",
            task_id=task.id,
            points_count=len(request.points),
            duration_hours=request.duration_hours
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Batch weather simulation task started",
            "points_count": len(request.points),
            "estimated_duration_minutes": len(request.points) * 2  # Rough estimate
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start batch weather simulation: {str(e)}")


@router.get("/forecast/{latitude}/{longitude}")
async def get_weather_forecast(
    latitude: float = Query(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Query(..., ge=-180, le=180, description="Longitude in degrees"),
    elevation: float = Query(default=0.0, description="Elevation in meters"),
    hours: int = Query(default=24, ge=1, le=168, description="Forecast hours")
) -> Dict[str, Any]:
    """
    Get a quick weather forecast for a specific location.
    This endpoint provides immediate results for simple forecasts.
    """
    try:
        # For immediate results, we'll use a simplified forecast
        # In production, this might query cached results or use a faster model
        
        from ...climate.weather_engine import WeatherSimulationEngine
        from ...climate.models import GeographicPoint
        
        point = GeographicPoint(latitude, longitude, elevation)
        weather_engine = WeatherSimulationEngine()
        
        # Generate forecast
        forecast = weather_engine.generate_weather_forecast(
            point, datetime.now(), hours, 1
        )
        
        # Convert to response format
        conditions = []
        for i, condition in enumerate(forecast.conditions):
            conditions.append({
                "hour": i,
                "temperature": round(condition.temperature, 1),
                "humidity": round(condition.humidity, 1),
                "wind_speed": round(condition.wind_speed, 1),
                "wind_direction": round(condition.wind_direction, 1),
                "precipitation": round(condition.precipitation, 2),
                "cloud_cover": round(condition.cloud_cover, 1),
                "visibility": round(condition.visibility, 1),
                "uv_index": round(condition.uv_index, 1)
            })
        
        return {
            "location": {
                "latitude": latitude,
                "longitude": longitude,
                "elevation": elevation
            },
            "forecast_hours": hours,
            "generated_at": datetime.now().isoformat(),
            "conditions": conditions
        }
        
    except Exception as e:
        logger.log_error(e, {
            "latitude": latitude,
            "longitude": longitude,
            "hours": hours
        })
        raise HTTPException(status_code=500, detail=f"Failed to generate forecast: {str(e)}")


@router.get("/climate-zones")
async def get_climate_zones() -> Dict[str, Any]:
    """Get information about California climate zones."""
    from ...climate.weather_engine import CaliforniaClimateZones
    
    zones = {}
    for zone_name, zone_data in CaliforniaClimateZones.ZONES.items():
        zones[zone_name] = {
            "bounds": zone_data["bounds"],
            "characteristics": zone_data["characteristics"]
        }
    
    return {
        "climate_zones": zones,
        "description": "California climate zone definitions for weather modeling"
    }


@router.get("/grid-info")
async def get_grid_info(
    resolution: float = Query(default=0.1, ge=0.01, le=1.0, description="Grid resolution in degrees")
) -> Dict[str, Any]:
    """Get information about the climate model grid."""
    from ...climate.weather_engine import WeatherSimulationEngine
    
    weather_engine = WeatherSimulationEngine()
    grid = weather_engine.create_california_grid(resolution)
    
    return {
        "resolution": resolution,
        "bounds": grid.bounds,
        "total_points": len(grid.points),
        "estimated_memory_mb": len(grid.points) * 0.1,  # Rough estimate
        "estimated_processing_time_minutes": len(grid.points) * 0.01  # Rough estimate
    }
