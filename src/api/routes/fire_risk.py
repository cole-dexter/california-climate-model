"""
Fire risk assessment API endpoints.
"""

from fastapi import APIRouter, HTTPException, BackgroundTasks, Query
from datetime import datetime
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from ...workers.fire_risk_worker import (
    assess_fire_risk, batch_fire_risk_assessment, predict_fire_spread,
    generate_fire_risk_map
)
from ...utils.logging import ClimateModelLogger

router = APIRouter()
logger = ClimateModelLogger("fire_risk_api")


class FireRiskAssessmentRequest(BaseModel):
    """Request model for fire risk assessment."""
    latitude: float = Field(..., ge=-90, le=90, description="Latitude in degrees")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in degrees")
    elevation: float = Field(default=0.0, description="Elevation in meters")
    temperature: float = Field(..., description="Temperature in Celsius")
    humidity: float = Field(..., ge=0, le=100, description="Humidity percentage")
    pressure: float = Field(..., description="Atmospheric pressure in hPa")
    wind_speed: float = Field(..., ge=0, description="Wind speed in m/s")
    wind_direction: float = Field(..., ge=0, le=360, description="Wind direction in degrees")
    precipitation: float = Field(default=0.0, ge=0, description="Precipitation in mm/hour")
    cloud_cover: float = Field(default=0.0, ge=0, le=100, description="Cloud cover percentage")
    visibility: float = Field(default=15.0, ge=0, description="Visibility in km")
    uv_index: float = Field(default=5.0, ge=0, le=11, description="UV index")
    days_since_rain: int = Field(default=0, ge=0, description="Days since last significant rainfall")
    seasonal_precipitation: float = Field(default=0.0, ge=0, description="Seasonal precipitation in mm")


class FireSpreadRequest(BaseModel):
    """Request model for fire spread prediction."""
    ignition_latitude: float = Field(..., ge=-90, le=90, description="Ignition latitude in degrees")
    ignition_longitude: float = Field(..., ge=-180, le=180, description="Ignition longitude in degrees")
    ignition_elevation: float = Field(default=0.0, description="Ignition elevation in meters")
    temperature: float = Field(..., description="Temperature in Celsius")
    humidity: float = Field(..., ge=0, le=100, description="Humidity percentage")
    pressure: float = Field(..., description="Atmospheric pressure in hPa")
    wind_speed: float = Field(..., ge=0, description="Wind speed in m/s")
    wind_direction: float = Field(..., ge=0, le=360, description="Wind direction in degrees")
    precipitation: float = Field(default=0.0, ge=0, description="Precipitation in mm/hour")
    cloud_cover: float = Field(default=0.0, ge=0, le=100, description="Cloud cover percentage")
    visibility: float = Field(default=15.0, ge=0, description="Visibility in km")
    uv_index: float = Field(default=5.0, ge=0, le=11, description="UV index")
    vegetation_type: str = Field(..., description="Type of vegetation")
    time_hours: float = Field(default=24.0, ge=0.1, le=168.0, description="Prediction time in hours")


class FireRiskMapRequest(BaseModel):
    """Request model for fire risk map generation."""
    north: float = Field(..., description="Northern boundary in degrees")
    south: float = Field(..., description="Southern boundary in degrees")
    east: float = Field(..., description="Eastern boundary in degrees")
    west: float = Field(..., description="Western boundary in degrees")
    resolution: float = Field(default=0.1, ge=0.01, le=1.0, description="Map resolution in degrees")
    temperature: Optional[float] = Field(default=None, description="Temperature in Celsius")
    humidity: Optional[float] = Field(default=None, ge=0, le=100, description="Humidity percentage")
    wind_speed: Optional[float] = Field(default=None, ge=0, description="Wind speed in m/s")


@router.post("/assess")
async def assess_fire_risk_endpoint(
    request: FireRiskAssessmentRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Assess fire risk for a specific location and conditions.
    
    Args:
        request: Fire risk assessment request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Prepare data for worker
        point_data = {
            "lat": request.latitude,
            "lon": request.longitude,
            "elevation": request.elevation
        }
        
        conditions_data = {
            "temperature": request.temperature,
            "humidity": request.humidity,
            "pressure": request.pressure,
            "wind_speed": request.wind_speed,
            "wind_direction": request.wind_direction,
            "precipitation": request.precipitation,
            "cloud_cover": request.cloud_cover,
            "visibility": request.visibility,
            "uv_index": request.uv_index
        }
        
        # Start async task
        task = assess_fire_risk.delay(
            point_data,
            conditions_data,
            request.days_since_rain,
            request.seasonal_precipitation
        )
        
        logger.logger.info(
            "Fire risk assessment task started",
            task_id=task.id,
            latitude=request.latitude,
            longitude=request.longitude
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire risk assessment task started",
            "estimated_duration_minutes": 1
        }
        
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire risk assessment: {str(e)}")


@router.post("/assess-batch")
async def assess_fire_risk_batch_endpoint(
    requests: List[FireRiskAssessmentRequest],
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Assess fire risk for multiple locations in batch.
    
    Args:
        requests: List of fire risk assessment requests
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate batch size
        if len(requests) > 50:
            raise HTTPException(
                status_code=400,
                detail="Maximum 50 assessments allowed per batch request"
            )
        
        # Prepare batch data
        assessment_data = []
        for req in requests:
            point_data = {
                "lat": req.latitude,
                "lon": req.longitude,
                "elevation": req.elevation
            }
            
            conditions_data = {
                "temperature": req.temperature,
                "humidity": req.humidity,
                "pressure": req.pressure,
                "wind_speed": req.wind_speed,
                "wind_direction": req.wind_direction,
                "precipitation": req.precipitation,
                "cloud_cover": req.cloud_cover,
                "visibility": req.visibility,
                "uv_index": req.uv_index
            }
            
            assessment_data.append({
                "point_data": point_data,
                "conditions_data": conditions_data,
                "days_since_rain": req.days_since_rain,
                "seasonal_precipitation": req.seasonal_precipitation
            })
        
        # Start async task
        task = batch_fire_risk_assessment.delay(assessment_data)
        
        logger.logger.info(
            "Batch fire risk assessment task started",
            task_id=task.id,
            assessments_count=len(requests)
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Batch fire risk assessment task started",
            "assessments_count": len(requests),
            "estimated_duration_minutes": len(requests) * 0.5
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"requests_count": len(requests)})
        raise HTTPException(status_code=500, detail=f"Failed to start batch fire risk assessment: {str(e)}")


@router.post("/predict-spread")
async def predict_fire_spread_endpoint(
    request: FireSpreadRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Predict fire spread from an ignition point.
    
    Args:
        request: Fire spread prediction request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate vegetation type
        valid_vegetation_types = [
            "chaparral", "oak_woodland", "coniferous_forest",
            "grassland", "desert_shrub", "agricultural"
        ]
        if request.vegetation_type not in valid_vegetation_types:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid vegetation type. Must be one of: {valid_vegetation_types}"
            )
        
        # Prepare data for worker
        ignition_point_data = {
            "lat": request.ignition_latitude,
            "lon": request.ignition_longitude,
            "elevation": request.ignition_elevation
        }
        
        conditions_data = {
            "temperature": request.temperature,
            "humidity": request.humidity,
            "pressure": request.pressure,
            "wind_speed": request.wind_speed,
            "wind_direction": request.wind_direction,
            "precipitation": request.precipitation,
            "cloud_cover": request.cloud_cover,
            "visibility": request.visibility,
            "uv_index": request.uv_index
        }
        
        # Start async task
        task = predict_fire_spread.delay(
            ignition_point_data,
            conditions_data,
            request.vegetation_type,
            request.time_hours
        )
        
        logger.logger.info(
            "Fire spread prediction task started",
            task_id=task.id,
            ignition_lat=request.ignition_latitude,
            ignition_lon=request.ignition_longitude,
            vegetation_type=request.vegetation_type
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire spread prediction task started",
            "estimated_duration_minutes": 2
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire spread prediction: {str(e)}")


@router.post("/generate-map")
async def generate_fire_risk_map_endpoint(
    request: FireRiskMapRequest,
    background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    """
    Generate a fire risk map for a specified area.
    
    Args:
        request: Fire risk map generation request
        background_tasks: FastAPI background tasks
        
    Returns:
        Task information for async processing
    """
    try:
        # Validate bounds
        if request.north <= request.south or request.east <= request.west:
            raise HTTPException(
                status_code=400,
                detail="Invalid bounds: north > south and east > west required"
            )
        
        # Calculate area and validate size
        area_degrees = (request.north - request.south) * (request.east - request.west)
        estimated_points = area_degrees / (request.resolution ** 2)
        
        if estimated_points > 10000:
            raise HTTPException(
                status_code=400,
                detail="Area too large. Maximum 10,000 points allowed. Reduce area or increase resolution."
            )
        
        # Prepare bounds
        bounds = {
            "north": request.north,
            "south": request.south,
            "east": request.east,
            "west": request.west
        }
        
        # Prepare conditions (if provided)
        conditions_data = None
        if all([request.temperature is not None, request.humidity is not None, request.wind_speed is not None]):
            conditions_data = {
                "temperature": request.temperature,
                "humidity": request.humidity,
                "pressure": 1013.25,  # Default pressure
                "wind_speed": request.wind_speed,
                "wind_direction": 180.0,  # Default direction
                "precipitation": 0.0,
                "cloud_cover": 30.0,
                "visibility": 15.0,
                "uv_index": 5.0
            }
        
        # Start async task
        task = generate_fire_risk_map.delay(
            bounds,
            request.resolution,
            conditions_data
        )
        
        logger.logger.info(
            "Fire risk map generation task started",
            task_id=task.id,
            bounds=bounds,
            resolution=request.resolution,
            estimated_points=estimated_points
        )
        
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire risk map generation task started",
            "bounds": bounds,
            "resolution": request.resolution,
            "estimated_points": int(estimated_points),
            "estimated_duration_minutes": int(estimated_points / 100)  # Rough estimate
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"request": request.dict()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire risk map generation: {str(e)}")


@router.get("/quick-assessment/{latitude}/{longitude}")
async def quick_fire_risk_assessment(
    latitude: float = Query(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Query(..., ge=-180, le=180, description="Longitude in degrees"),
    elevation: float = Query(default=0.0, description="Elevation in meters"),
    temperature: float = Query(default=25.0, description="Temperature in Celsius"),
    humidity: float = Query(default=50.0, ge=0, le=100, description="Humidity percentage"),
    wind_speed: float = Query(default=5.0, ge=0, description="Wind speed in m/s")
) -> Dict[str, Any]:
    """
    Get a quick fire risk assessment for a specific location.
    This endpoint provides immediate results for simple assessments.
    """
    try:
        from ...fire_risk.fire_risk_engine import FireRiskEngine
        from ...climate.models import GeographicPoint, AtmosphericConditions
        
        # Create point and conditions
        point = GeographicPoint(latitude, longitude, elevation)
        conditions = AtmosphericConditions(
            temperature=temperature,
            humidity=humidity,
            pressure=1013.25,  # Default pressure
            wind_speed=wind_speed,
            wind_direction=180.0,  # Default direction
            precipitation=0.0,
            cloud_cover=30.0,
            visibility=15.0,
            uv_index=5.0
        )
        
        # Assess fire risk
        fire_engine = FireRiskEngine()
        assessment = fire_engine.assess_fire_risk(point, conditions)
        
        return {
            "location": {
                "latitude": latitude,
                "longitude": longitude,
                "elevation": elevation
            },
            "risk_level": assessment.risk_level.value,
            "risk_score": round(assessment.risk_score, 3),
            "confidence": round(assessment.confidence, 3),
            "risk_factors": {
                "temperature": round(assessment.risk_factors.temperature, 1),
                "humidity": round(assessment.risk_factors.humidity, 1),
                "wind_speed": round(assessment.risk_factors.wind_speed, 1),
                "fuel_moisture": round(assessment.risk_factors.fuel_moisture, 1),
                "drought_index": round(assessment.risk_factors.drought_index, 3)
            },
            "recommendations": assessment.recommendations[:3],  # Top 3 recommendations
            "generated_at": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.log_error(e, {
            "latitude": latitude,
            "longitude": longitude,
            "temperature": temperature,
            "humidity": humidity,
            "wind_speed": wind_speed
        })
        raise HTTPException(status_code=500, detail=f"Failed to generate quick assessment: {str(e)}")


@router.get("/vegetation-types")
async def get_vegetation_types() -> Dict[str, Any]:
    """Get information about supported vegetation types."""
    from ...fire_risk.fire_risk_engine import CaliforniaVegetationTypes
    
    vegetation_types = {}
    for name, veg_type in CaliforniaVegetationTypes.VEGETATION_TYPES.items():
        vegetation_types[name] = {
            "fuel_load": veg_type.fuel_load,
            "moisture_content": veg_type.moisture_content,
            "flammability": veg_type.flammability,
            "spread_rate": veg_type.spread_rate,
            "heat_content": veg_type.heat_content
        }
    
    return {
        "vegetation_types": vegetation_types,
        "description": "California vegetation types for fire risk assessment"
    }
