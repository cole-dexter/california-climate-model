"""
Wildfire risk assessment, FWI, and Rothermel fire spread API endpoints.
"""

from datetime import datetime
from typing import Dict, Any, List, Literal, Optional, Union
from fastapi import APIRouter, HTTPException, BackgroundTasks, Path, Query
from pydantic import BaseModel, Field

from ...climate.models import GeographicPoint, AtmosphericConditions, ClimateScenario
from ...climate.weather_engine import WeatherSimulationEngine
from ...fire_risk.fire_risk_engine import FireRiskEngine, CaliforniaVegetationTypes
from ...fire_risk.fire_indices import ROTHERMEL_FUEL_MODELS
from ...fire_risk.grid_spread import MAX_ADDITIONAL_IGNITIONS, MAX_MEMBERS
from ...workers.fire_risk_worker import (
    assess_fire_risk,
    batch_fire_risk_assessment,
    predict_fire_spread,
    generate_fire_risk_map,
)
from ...utils.logging import ClimateModelLogger

router = APIRouter()
logger = ClimateModelLogger("fire_risk_api")

# Shared singletons so the ML ensemble is trained once per process
_fire_engine = FireRiskEngine()
_weather_engine = WeatherSimulationEngine()


class FireRiskAssessmentRequest(BaseModel):
    """Request model for fire risk assessment."""

    latitude: float = Field(..., ge=-90, le=90, description="Latitude in degrees")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude in degrees")
    elevation: float = Field(default=0.0, description="Elevation in meters (0 = auto California DEM)")
    temperature: float = Field(..., description="Temperature in Celsius")
    humidity: float = Field(..., ge=0, le=100, description="Relative humidity percentage")
    pressure: float = Field(default=1013.25, description="Atmospheric pressure in hPa")
    wind_speed: float = Field(..., ge=0, description="Wind speed in m/s")
    wind_direction: float = Field(default=180.0, ge=0, le=360, description="Wind direction in degrees")
    precipitation: float = Field(default=0.0, ge=0, description="Precipitation in mm/hour")
    cloud_cover: float = Field(default=15.0, ge=0, le=100, description="Cloud cover percentage")
    visibility: float = Field(default=15.0, ge=0, description="Visibility in km")
    uv_index: float = Field(default=6.0, ge=0, le=14, description="UV index")
    days_since_rain: int = Field(default=14, ge=0, description="Days since last significant rainfall")
    seasonal_precipitation: float = Field(default=150.0, ge=0, description="Seasonal precipitation in mm")


class FireSpreadRequest(BaseModel):
    """Request model for Rothermel elliptical fire spread prediction."""

    ignition_latitude: float = Field(..., ge=-90, le=90, description="Ignition latitude in degrees")
    ignition_longitude: float = Field(..., ge=-180, le=180, description="Ignition longitude in degrees")
    ignition_elevation: float = Field(default=0.0, description="Ignition elevation in meters (0 = auto DEM)")
    temperature: float = Field(..., description="Temperature in Celsius")
    humidity: float = Field(..., ge=0, le=100, description="Humidity percentage")
    pressure: float = Field(default=1013.25, description="Atmospheric pressure in hPa")
    wind_speed: float = Field(..., ge=0, description="10m wind speed in m/s")
    wind_direction: float = Field(..., ge=0, le=360, description="Wind direction (FROM, degrees)")
    precipitation: float = Field(default=0.0, ge=0, description="Precipitation in mm/hour")
    cloud_cover: float = Field(default=10.0, ge=0, le=100, description="Cloud cover percentage")
    visibility: float = Field(default=15.0, ge=0, description="Visibility in km")
    uv_index: float = Field(default=7.0, ge=0, le=30, description="UV index")
    vegetation_type: Optional[str] = Field(default=None, description="Vegetation type (auto-detected if omitted)")
    time_hours: float = Field(default=6.0, ge=0.1, le=168.0, description="Spread projection hours")
    days_since_rain: int = Field(default=21, ge=0, description="Days since last significant rainfall")
    month: int = Field(default=9, ge=1, le=12, description="Local month at ignition for live fuel moisture")


class FireRiskMapRequest(BaseModel):
    """Request model for async fire risk map generation."""

    north: float = Field(..., description="Northern boundary in degrees")
    south: float = Field(..., description="Southern boundary in degrees")
    east: float = Field(..., description="Eastern boundary in degrees")
    west: float = Field(..., description="Western boundary in degrees")
    resolution: float = Field(default=0.25, ge=0.05, le=1.0, description="Map resolution in degrees")
    temperature: Optional[float] = Field(default=None, description="Temperature in Celsius")
    humidity: Optional[float] = Field(default=None, ge=0, le=100, description="Humidity percentage")
    wind_speed: Optional[float] = Field(default=None, ge=0, description="Wind speed in m/s")


def _serialize_assessment(assessment) -> Dict[str, Any]:
    """Convert a FireRiskAssessment object into a clean API response dict."""
    idx = assessment.fire_indices
    return {
        "location": {
            "latitude": assessment.location.latitude,
            "longitude": assessment.location.longitude,
            "elevation_m": round(assessment.location.elevation, 1),
        },
        "vegetation_type": assessment.vegetation_type,
        "risk_level": assessment.risk_level.value,
        "risk_score": round(assessment.risk_score, 4),
        "ml_risk_score": assessment.ml_risk_score,
        "confidence": round(assessment.confidence, 3),
        "confidence_basis": "Heuristic input quality. See /api/v1/occurrence for fitted discovery probabilities.",
        "fire_indices": {
            "ffmc": idx.ffmc,
            "dmc": idx.dmc,
            "dc": idx.dc,
            "isi": idx.isi,
            "bui": idx.bui,
            "fwi": idx.fwi,
            "dsr": idx.dsr,
            "fosberg_ffwi": idx.fosberg_ffwi,
            "hdw_index": idx.hdw_index,
            "vpd_kpa": idx.vpd_kpa,
            "red_flag_warning": idx.red_flag_warning,
        }
        if idx is not None
        else None,
        "risk_factors": {
            "temperature": round(assessment.risk_factors.temperature, 2),
            "humidity": round(assessment.risk_factors.humidity, 1),
            "wind_speed": round(assessment.risk_factors.wind_speed, 2),
            "fuel_moisture": round(assessment.risk_factors.fuel_moisture, 2),
            "vegetation_density": round(assessment.risk_factors.vegetation_density, 3),
            "slope_angle": round(assessment.risk_factors.slope_angle, 2),
            "aspect": round(assessment.risk_factors.aspect, 1),
            "drought_index": round(assessment.risk_factors.drought_index, 4),
        },
        "recommendations": assessment.recommendations,
        "generated_at": assessment.assessment_time.isoformat(),
    }


@router.post("/assess")
async def assess_fire_risk_endpoint(
    request: FireRiskAssessmentRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue an asynchronous fire risk assessment task."""
    try:
        point_data = {
            "lat": request.latitude,
            "lon": request.longitude,
            "elevation": request.elevation,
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
            "uv_index": request.uv_index,
        }
        task = assess_fire_risk.delay(
            point_data, conditions_data, request.days_since_rain, request.seasonal_precipitation
        )
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire risk assessment task started",
        }
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire risk assessment: {exc}")


@router.post("/assess-batch")
async def assess_fire_risk_batch_endpoint(
    requests: List[FireRiskAssessmentRequest],
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue a batch fire risk assessment task."""
    try:
        if len(requests) > 50:
            raise HTTPException(status_code=400, detail="Maximum 50 assessments allowed per batch")

        assessment_data = [
            {
                "point_data": {"lat": r.latitude, "lon": r.longitude, "elevation": r.elevation},
                "conditions_data": {
                    "temperature": r.temperature,
                    "humidity": r.humidity,
                    "pressure": r.pressure,
                    "wind_speed": r.wind_speed,
                    "wind_direction": r.wind_direction,
                    "precipitation": r.precipitation,
                    "cloud_cover": r.cloud_cover,
                    "visibility": r.visibility,
                    "uv_index": r.uv_index,
                },
                "days_since_rain": r.days_since_rain,
                "seasonal_precipitation": r.seasonal_precipitation,
            }
            for r in requests
        ]
        task = batch_fire_risk_assessment.delay(assessment_data)
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Batch fire risk assessment task started",
            "assessments_count": len(requests),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"requests_count": len(requests)})
        raise HTTPException(status_code=500, detail=f"Failed to start batch assessment: {exc}")


@router.post("/predict-spread")
async def predict_fire_spread_endpoint(
    request: FireSpreadRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue an asynchronous Rothermel fire spread prediction task."""
    try:
        valid_types = list(ROTHERMEL_FUEL_MODELS.keys())
        veg = request.vegetation_type or _fire_engine.determine_vegetation_type(
            GeographicPoint(request.ignition_latitude, request.ignition_longitude, request.ignition_elevation)
        )
        if veg not in valid_types:
            raise HTTPException(status_code=400, detail=f"Invalid vegetation type. Valid: {valid_types}")

        task = predict_fire_spread.delay(
            {
                "lat": request.ignition_latitude,
                "lon": request.ignition_longitude,
                "elevation": request.ignition_elevation,
            },
            {
                "temperature": request.temperature,
                "humidity": request.humidity,
                "pressure": request.pressure,
                "wind_speed": request.wind_speed,
                "wind_direction": request.wind_direction,
                "precipitation": request.precipitation,
                "cloud_cover": request.cloud_cover,
                "visibility": request.visibility,
                "uv_index": request.uv_index,
            },
            veg,
            request.time_hours,
            days_since_rain=request.days_since_rain,
            month=request.month,
        )
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire spread prediction task started",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire spread prediction: {exc}")


@router.post("/spread-immediate")
async def predict_fire_spread_immediate(request: FireSpreadRequest) -> Dict[str, Any]:
    """
    Immediately compute Rothermel (1972) elliptical surface fire spread, Byram
    fireline intensity, flame length, NWCG suppression difficulty, and a GeoJSON
    predicted fire perimeter polygon.
    """
    try:
        valid_types = list(ROTHERMEL_FUEL_MODELS.keys())
        if request.vegetation_type is not None and request.vegetation_type not in valid_types:
            raise HTTPException(status_code=400, detail=f"Invalid vegetation type. Valid: {valid_types}")

        point = GeographicPoint(
            request.ignition_latitude, request.ignition_longitude, request.ignition_elevation
        )
        conditions = AtmosphericConditions(
            temperature=request.temperature,
            humidity=request.humidity,
            pressure=request.pressure,
            wind_speed=request.wind_speed,
            wind_direction=request.wind_direction,
            precipitation=request.precipitation,
            cloud_cover=request.cloud_cover,
            visibility=request.visibility,
            uv_index=request.uv_index,
        )
        result = _fire_engine.predict_fire_spread(
            point,
            conditions,
            vegetation_type=request.vegetation_type,
            time_hours=request.time_hours,
            days_since_rain=request.days_since_rain,
            month=request.month,
        )
        ignition = result["ignition_point"]
        result["ignition_point"] = {
            "latitude": ignition.latitude,
            "longitude": ignition.longitude,
            "elevation_m": round(ignition.elevation, 1),
        }
        result["generated_at"] = datetime.now().isoformat()
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to compute fire spread: {exc}")


@router.post("/generate-map")
async def generate_fire_risk_map_endpoint(
    request: FireRiskMapRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Queue an asynchronous spatial fire risk map task."""
    try:
        if request.north <= request.south or request.east <= request.west:
            raise HTTPException(status_code=400, detail="Invalid bounds: north > south and east > west required")

        estimated_points = ((request.north - request.south) * (request.east - request.west)) / (
            request.resolution ** 2
        )
        if estimated_points > 10000:
            raise HTTPException(status_code=400, detail="Area too large (max 10,000 grid points)")

        bounds = {
            "north": request.north,
            "south": request.south,
            "east": request.east,
            "west": request.west,
        }
        conditions_data = None
        if all(v is not None for v in (request.temperature, request.humidity, request.wind_speed)):
            conditions_data = {
                "temperature": request.temperature,
                "humidity": request.humidity,
                "pressure": 1013.25,
                "wind_speed": request.wind_speed,
                "wind_direction": 180.0,
                "precipitation": 0.0,
                "cloud_cover": 20.0,
                "visibility": 15.0,
                "uv_index": 6.0,
            }
        task = generate_fire_risk_map.delay(bounds, request.resolution, conditions_data)
        return {
            "task_id": task.id,
            "status": "started",
            "message": "Fire risk map generation task started",
            "bounds": bounds,
            "estimated_points": int(estimated_points),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.log_error(exc, {"request": request.model_dump()})
        raise HTTPException(status_code=500, detail=f"Failed to start fire risk map generation: {exc}")


@router.get("/quick-assessment/{latitude}/{longitude}")
async def quick_fire_risk_assessment(
    latitude: float = Path(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Path(..., ge=-180, le=180, description="Longitude in degrees"),
    elevation: float = Query(default=0.0, description="Elevation in meters (0 = auto California DEM)"),
    temperature: float = Query(default=28.0, description="Temperature in Celsius"),
    humidity: float = Query(default=35.0, ge=0, le=100, description="Humidity percentage"),
    wind_speed: float = Query(default=6.0, ge=0, description="Wind speed in m/s"),
    days_since_rain: int = Query(default=14, ge=0, description="Days since last significant rainfall"),
) -> Dict[str, Any]:
    """Get an immediate wildfire risk assessment with FWI, Fosberg FFWI, HDW, and ML ensemble."""
    try:
        point = GeographicPoint(latitude, longitude, elevation)
        conditions = AtmosphericConditions(
            temperature=temperature,
            humidity=humidity,
            pressure=1013.25,
            wind_speed=wind_speed,
            wind_direction=45.0,
            precipitation=0.0,
            cloud_cover=15.0,
            visibility=18.0,
            uv_index=7.0,
        )
        assessment = _fire_engine.assess_fire_risk(point, conditions, days_since_rain=days_since_rain)
        return _serialize_assessment(assessment)
    except Exception as exc:
        logger.log_error(exc, {"latitude": latitude, "longitude": longitude})
        raise HTTPException(status_code=500, detail=f"Failed to generate quick assessment: {exc}")


@router.get("/fwi/{latitude}/{longitude}")
def get_location_fwi(
    latitude: float = Path(..., ge=-90, le=90, description="Latitude in degrees"),
    longitude: float = Path(..., ge=-180, le=180, description="Longitude in degrees"),
    scenario: ClimateScenario = Query(default=ClimateScenario.BASELINE),
    days_since_rain: int = Query(default=35, ge=0, description="Days since last significant rainfall"),
    month: Optional[int] = Query(default=None, ge=1, le=12, description="Optional month override (1-12)"),
    hour: int = Query(default=0, ge=0, le=24),
    seed: int = Query(default=42, ge=0, le=2**32 - 1),
) -> Dict[str, Any]:
    """Simulate fire weather, modeled thresholds and risk for the selected scenario hour."""
    from ...climate.observatory import scenario_steps, weather_values

    elev = _weather_engine._estimate_elevation(latitude, longitude)
    pt = GeographicPoint(latitude, longitude, elev)
    step = list(scenario_steps(pt, scenario.value, month, seed, days_since_rain, hours=hour))[-1]
    assessment = _fire_engine.assess_fire_risk(
        pt, step.conditions, days_since_rain=step.dry_days, assessment_time=step.time, fire_indices=step.indices,
    )
    return {
        **_serialize_assessment(assessment),
        "status": "simulated", "scenario": scenario.value, "hour": hour, "seed": seed,
        "simulated_weather": weather_values(step.conditions),
        "critical_fire_weather": step.indices.red_flag_warning,
    }


@router.get("/vegetation-types")
async def get_vegetation_types() -> Dict[str, Any]:
    """Get supported California vegetation types and Scott & Burgan fuel model parameters."""
    vegetation_types = {}
    for name, veg in CaliforniaVegetationTypes.VEGETATION_TYPES.items():
        fuel = ROTHERMEL_FUEL_MODELS.get(name)
        vegetation_types[name] = {
            "fuel_load_kg_m2": veg.fuel_load,
            "moisture_content_pct": veg.moisture_content,
            "flammability": veg.flammability,
            "spread_rate_ms": veg.spread_rate,
            "heat_content_mj_kg": veg.heat_content,
            "fuel_model_code": veg.fuel_model_code,
            "fuel_model_name": fuel.name if fuel else None,
        }
    return {
        "vegetation_types": vegetation_types,
        "description": "California vegetation types mapped to Scott & Burgan (2005) fuel models",
    }


@router.get("/history")
async def get_fire_history() -> Dict[str, Any]:
    """Get historical California wildfire incidents and annual CAL FIRE statistics (2017-2024)."""
    return _fire_engine.load_fire_history()


@router.get("/model-info")
async def get_model_info() -> Dict[str, Any]:
    """Get synthetic holdout metrics and model metadata."""
    return {
        "ensemble": "RandomForestRegressor + GradientBoostingRegressor (50/50 blend)",
        "features": [
            "temperature", "humidity", "wind_speed", "precipitation",
            "fuel_moisture", "vegetation_density", "slope_angle",
            "aspect", "elevation", "drought_index",
        ],
        "validation_metrics": _fire_engine.ml_metrics,
        "validation_source": "Held-out synthetic samples generated from the fire-weather equations",
        "indices_implemented": [
            "Canadian FWI (FFMC, DMC, DC, ISI, BUI, FWI, DSR)",
            "Fosberg Fire Weather Index (FFWI)",
            "Hot-Dry-Windy Index (HDW)",
            "Modeled critical fire weather thresholds",
            "Rothermel (1972) Surface Fire Spread & Byram Fireline Intensity",
            "2D Terrain-Aware Cellular Rothermel Spread & Monte Carlo Burn Probability",
        ],
    }


class SpreadWeatherStep(BaseModel):
    """Weather starting at an elapsed hour. Speeds in m/s, wind from meteorological degrees."""

    hour: int = Field(default=0, ge=0, le=48)
    wind_speed: Optional[float] = Field(default=None, ge=0)
    wind_direction: Optional[float] = Field(default=None, ge=0, le=360)
    temperature: Optional[float] = Field(default=None)
    humidity: Optional[float] = Field(default=None, ge=0, le=100)
    precipitation: Optional[float] = Field(default=None, ge=0)
    fuel_moisture_pct: Optional[float] = Field(default=None, ge=2, le=35)


class LandscapeOptions(BaseModel):
    auto_expand: bool = Field(default=True, description="Rerun a boundary-limited grid at the same resolution")
    use_landscape: bool = Field(default=False, description="Sample 3DEP and LANDFIRE rasters")
    landscape_year: Literal[2016, 2025] = 2025


class SpreadLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class FuelBreak(SpreadLocation):
    radius_m: float = Field(gt=0, le=5000, description="Nonburnable circle applied to cell centers")


class GridFireSpreadRequest(LandscapeOptions):
    """Request model for 2D terrain-aware cellular Rothermel fire spread."""

    ignition_latitude: float = Field(..., ge=-90, le=90)
    ignition_longitude: float = Field(..., ge=-180, le=180)
    temperature: float = Field(default=32.0)
    humidity: float = Field(default=14.0, ge=1, le=100)
    wind_speed: float = Field(default=12.0, ge=0)
    wind_direction: float = Field(default=45.0, ge=0, le=360)
    precipitation: float = Field(default=0.0, ge=0)
    time_hours: float = Field(default=4.0, ge=0.5, le=48.0)
    cell_size_m: float = Field(default=120.0, ge=30.0, le=1000.0)
    grid_radius_cells: int = Field(default=32, ge=8, le=100)
    fuel_moisture_pct: float = Field(default=5.5, ge=2.0, le=30.0)
    wind_schedule: Optional[List[SpreadWeatherStep]] = Field(default=None, max_length=49)
    enable_spotting: bool = Field(default=True)
    dynamic_moisture: bool = Field(default=False)
    terrain_wind: bool = Field(default=False)
    physical_spotting: bool = Field(default=False)
    adaptive_resolution: bool = Field(default=False)
    incremental: bool = Field(default=False)
    diurnal_coupling: bool = Field(default=False)
    additional_ignitions: List[SpreadLocation] = Field(
        default_factory=list, max_length=MAX_ADDITIONAL_IGNITIONS, description="Extra simultaneous time-zero starts such as selected hotspots"
    )
    fuel_breaks: List[FuelBreak] = Field(
        default_factory=list, max_length=32, description="Hypothetical nonburnable patches for treatment scenarios"
    )


class MonteCarloFireRequest(LandscapeOptions):
    """Request model for Monte Carlo ensemble wildfire burn probability."""

    ignition_latitude: float = Field(..., ge=-90, le=90)
    ignition_longitude: float = Field(..., ge=-180, le=180)
    temperature: float = Field(default=33.0)
    humidity: float = Field(default=12.0, ge=1, le=100)
    wind_speed: float = Field(default=14.0, ge=0)
    wind_direction: float = Field(default=45.0, ge=0, le=360)
    time_hours: float = Field(default=4.0, ge=0.5, le=24.0)
    n_members: int = Field(default=48, ge=5, le=MAX_MEMBERS)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    precipitation: float = Field(default=0.0, ge=0)
    cell_size_m: float = Field(default=150.0, ge=50.0, le=1000.0)
    grid_radius_cells: int = Field(default=28, ge=8, le=60)


def _load_spread_landscape(request: Union[GridFireSpreadRequest, MonteCarloFireRequest]):
    if not request.use_landscape:
        return None
    from ...data_ingestion.landscape import load_landscape

    return load_landscape(
        request.ignition_latitude, request.ignition_longitude, request.cell_size_m, request.grid_radius_cells,
        year=request.landscape_year,
    )


@router.post("/spread-2d")
def predict_2d_terrain_fire_spread(request: GridFireSpreadRequest) -> Dict[str, Any]:
    """
    Run a 16-direction anisotropic 2D terrain-aware Rothermel wildfire propagation
    simulation using minimum-arrival-time Dijkstra marching over the California DEM
    with optional Albini (1979) downwind ember spotting and hourly shifting wind vectors.
    """
    from ...fire_risk.grid_spread import simulate_2d_terrain_fire_spread

    pt = GeographicPoint(request.ignition_latitude, request.ignition_longitude)
    cond = AtmosphericConditions(
        temperature=request.temperature,
        humidity=request.humidity,
        pressure=1013.25,
        wind_speed=request.wind_speed,
        wind_direction=request.wind_direction,
        precipitation=request.precipitation,
        cloud_cover=10.0,
        visibility=18.0,
        uv_index=7.0,
    )
    return simulate_2d_terrain_fire_spread(
        ignition_point=pt,
        conditions=cond,
        time_hours=request.time_hours,
        cell_size_m=request.cell_size_m,
        grid_radius_cells=request.grid_radius_cells,
        fuel_moisture_pct=request.fuel_moisture_pct,
        wind_schedule=[step.model_dump(exclude_none=True) for step in request.wind_schedule or []],
        landscape=_load_spread_landscape(request),
        enable_spotting=request.enable_spotting,
        dynamic_moisture=request.dynamic_moisture,
        terrain_wind=request.terrain_wind,
        physical_spotting=request.physical_spotting,
        adaptive_resolution=request.adaptive_resolution,
        incremental=request.incremental,
        diurnal_coupling=request.diurnal_coupling,
        auto_expand=request.auto_expand,
        additional_ignitions=[GeographicPoint(p.latitude, p.longitude) for p in request.additional_ignitions],
        fuel_breaks=[(GeographicPoint(p.latitude, p.longitude), p.radius_m) for p in request.fuel_breaks],
    )


@router.post("/monte-carlo")
def run_monte_carlo_ensemble(request: MonteCarloFireRequest) -> Dict[str, Any]:
    """
    Run an N-member Rayon-parallelized Monte Carlo ensemble wildfire simulation
    perturbing wind, temperature, humidity, and fuel moisture to generate
    10%/50%/90% burn probability contours and GeoJSON overlays.
    """
    from ...fire_risk.grid_spread import run_monte_carlo_fire_ensemble

    pt = GeographicPoint(request.ignition_latitude, request.ignition_longitude)
    cond = AtmosphericConditions(
        temperature=request.temperature,
        humidity=request.humidity,
        pressure=1013.25,
        wind_speed=request.wind_speed,
        wind_direction=request.wind_direction,
        precipitation=request.precipitation,
        cloud_cover=10.0,
        visibility=18.0,
        uv_index=7.0,
    )
    return run_monte_carlo_fire_ensemble(
        ignition_point=pt,
        base_conditions=cond,
        time_hours=request.time_hours,
        n_members=request.n_members,
        seed=request.seed,
        auto_expand=request.auto_expand,
        landscape=_load_spread_landscape(request),
        cell_size_m=request.cell_size_m,
        grid_radius_cells=request.grid_radius_cells,
    )


@router.get("/fwi-history/{station_id}")
async def get_fwi_history_endpoint(
    station_id: str = Path(..., description="NOAA station ID (e.g. KLAX, KSFO, KTRK)"),
    limit: int = Query(default=30, ge=1, le=365),
) -> Dict[str, Any]:
    """Get persisted day-over-day stateful Canadian FWI history for a station."""
    from ...db.database import init_db, get_session, get_station_fwi_history

    init_db()
    with get_session() as session:
        history = get_station_fwi_history(session, station_id.upper(), limit=limit)
    return {
        "station_id": station_id.upper(),
        "records": len(history),
        "history": history,
    }


@router.get("/backtest")
def run_wildfire_backtest_endpoint() -> Dict[str, Any]:
    """Compare reconstructed fire runs against historical acreage, risk tiers and expected flags."""
    from ...fire_risk.backtest import run_california_wildfire_backtest

    return run_california_wildfire_backtest(fire_engine=_fire_engine)
