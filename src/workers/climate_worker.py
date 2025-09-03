"""
Celery worker for climate simulation tasks.
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List
import traceback

from celery import current_task
from .celery_app import celery_app
from ..climate.weather_engine import WeatherSimulationEngine
from ..climate.models import GeographicPoint, ClimateSimulation
from ..utils.logging import ClimateModelLogger


@celery_app.task(bind=True, name='src.workers.climate_worker.simulate_weather')
def simulate_weather(self, point_data: Dict[str, Any], 
                    start_time: str, duration_hours: int = 24) -> Dict[str, Any]:
    """
    Simulate weather conditions for a specific geographic point.
    
    Args:
        point_data: Dictionary with lat, lon, elevation
        start_time: Start time as ISO string
        duration_hours: Duration of simulation in hours
        
    Returns:
        Dictionary with simulation results
    """
    logger = ClimateModelLogger("climate_worker")
    
    try:
        # Update task state
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Initializing weather simulation...'}
        )
        
        # Create geographic point
        point = GeographicPoint(
            latitude=point_data['lat'],
            longitude=point_data['lon'],
            elevation=point_data.get('elevation', 0.0)
        )
        
        # Parse start time
        start_dt = datetime.fromisoformat(start_time)
        
        # Initialize weather engine
        weather_engine = WeatherSimulationEngine()
        
        # Update progress
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Running weather simulation...'}
        )
        
        # Generate weather forecast
        forecast = weather_engine.generate_weather_forecast(
            point, start_dt, duration_hours, 1  # 1-hour timesteps
        )
        
        # Convert to serializable format
        result = {
            'location': {
                'lat': point.latitude,
                'lon': point.longitude,
                'elevation': point.elevation
            },
            'start_time': forecast.start_time.isoformat(),
            'end_time': forecast.end_time.isoformat(),
            'timestep_hours': forecast.timestep.total_seconds() / 3600,
            'conditions': []
        }
        
        for condition in forecast.conditions:
            result['conditions'].append({
                'temperature': condition.temperature,
                'humidity': condition.humidity,
                'pressure': condition.pressure,
                'wind_speed': condition.wind_speed,
                'wind_direction': condition.wind_direction,
                'precipitation': condition.precipitation,
                'cloud_cover': condition.cloud_cover,
                'visibility': condition.visibility,
                'uv_index': condition.uv_index,
                'dew_point': condition.dew_point,
                'heat_index': condition.heat_index,
                'wind_chill': condition.wind_chill
            })
        
        logger.log_simulation_complete(
            f"weather_{point.latitude}_{point.longitude}",
            0.0,  # Duration not tracked in this simple version
            {'conditions_count': len(result['conditions'])}
        )
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'point_data': point_data,
            'start_time': start_time
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(bind=True, name='src.workers.climate_worker.run_climate_simulation')
def run_climate_simulation(self, simulation_id: str, 
                          start_time: str, duration_days: int = 7,
                          grid_resolution: float = 0.1) -> Dict[str, Any]:
    """
    Run a complete climate simulation for California.
    
    Args:
        simulation_id: Unique simulation identifier
        start_time: Start time as ISO string
        duration_days: Simulation duration in days
        grid_resolution: Grid resolution in degrees
        
    Returns:
        Dictionary with simulation results
    """
    logger = ClimateModelLogger("climate_worker")
    
    try:
        # Update task state
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Initializing climate simulation...'}
        )
        
        # Parse start time
        start_dt = datetime.fromisoformat(start_time)
        
        # Initialize weather engine
        weather_engine = WeatherSimulationEngine()
        
        # Update progress
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Creating climate grid...'}
        )
        
        # Run climate simulation
        simulation = weather_engine.run_climate_simulation(
            simulation_id, start_dt, duration_days, grid_resolution
        )
        
        # Update progress
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Processing simulation results...'}
        )
        
        # Convert to serializable format
        result = {
            'simulation_id': simulation.simulation_id,
            'start_time': simulation.start_time.isoformat(),
            'end_time': simulation.end_time.isoformat(),
            'grid': {
                'resolution': simulation.grid.resolution,
                'bounds': simulation.grid.bounds,
                'point_count': len(simulation.grid.points)
            },
            'weather_forecasts': [],
            'metadata': simulation.metadata
        }
        
        # Process weather forecasts (sample for performance)
        for forecast in simulation.weather_forecasts[:10]:  # Limit for serialization
            forecast_data = {
                'location': {
                    'lat': forecast.location.latitude,
                    'lon': forecast.location.longitude,
                    'elevation': forecast.location.elevation
                },
                'start_time': forecast.start_time.isoformat(),
                'end_time': forecast.end_time.isoformat(),
                'condition_count': len(forecast.conditions)
            }
            result['weather_forecasts'].append(forecast_data)
        
        logger.log_simulation_complete(
            simulation_id,
            0.0,  # Duration not tracked in this simple version
            {
                'grid_points': len(simulation.grid.points),
                'forecasts': len(simulation.weather_forecasts)
            }
        )
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'simulation_id': simulation_id,
            'start_time': start_time
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(bind=True, name='src.workers.climate_worker.batch_weather_simulation')
def batch_weather_simulation(self, points_data: List[Dict[str, Any]], 
                           start_time: str, duration_hours: int = 24) -> List[Dict[str, Any]]:
    """
    Run weather simulation for multiple points in batch.
    
    Args:
        points_data: List of point dictionaries
        start_time: Start time as ISO string
        duration_hours: Duration of simulation in hours
        
    Returns:
        List of simulation results
    """
    logger = ClimateModelLogger("climate_worker")
    results = []
    
    try:
        total_points = len(points_data)
        
        for i, point_data in enumerate(points_data):
            # Update progress
            progress = (i / total_points) * 100
            self.update_state(
                state='PROGRESS',
                meta={
                    'status': f'Processing point {i+1}/{total_points}',
                    'progress': progress
                }
            )
            
            # Run simulation for this point
            result = simulate_weather.delay(point_data, start_time, duration_hours).get()
            results.append(result)
        
        logger.log_simulation_complete(
            f"batch_weather_{len(points_data)}_points",
            0.0,
            {'points_processed': len(results)}
        )
        
        return results
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'points_count': len(points_data),
            'start_time': start_time
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(name='src.workers.climate_worker.update_daily_climate_data')
def update_daily_climate_data() -> Dict[str, Any]:
    """
    Periodic task to update daily climate data.
    This would typically fetch data from external sources.
    """
    logger = ClimateModelLogger("climate_worker")
    
    try:
        # In a real implementation, this would:
        # 1. Fetch latest weather data from NOAA/other sources
        # 2. Process and store the data
        # 3. Update climate models
        
        logger.log_data_ingestion("daily_climate_update", 0, 0)
        
        return {
            'status': 'success',
            'message': 'Daily climate data update completed',
            'timestamp': datetime.now().isoformat()
        }
        
    except Exception as exc:
        logger.log_error(exc, {'task': 'update_daily_climate_data'})
        raise


@celery_app.task(bind=True, name='src.workers.climate_worker.validate_simulation_parameters')
def validate_simulation_parameters(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validate simulation parameters before running simulation.
    
    Args:
        parameters: Dictionary of simulation parameters
        
    Returns:
        Validation results
    """
    logger = ClimateModelLogger("climate_worker")
    
    try:
        errors = []
        warnings = []
        
        # Validate required parameters
        required_params = ['start_time', 'duration_days']
        for param in required_params:
            if param not in parameters:
                errors.append(f"Missing required parameter: {param}")
        
        # Validate start time
        if 'start_time' in parameters:
            try:
                start_dt = datetime.fromisoformat(parameters['start_time'])
                if start_dt < datetime.now() - timedelta(days=30):
                    warnings.append("Start time is more than 30 days in the past")
                if start_dt > datetime.now() + timedelta(days=365):
                    warnings.append("Start time is more than 1 year in the future")
            except ValueError:
                errors.append("Invalid start_time format (use ISO format)")
        
        # Validate duration
        if 'duration_days' in parameters:
            duration = parameters['duration_days']
            if not isinstance(duration, (int, float)) or duration <= 0:
                errors.append("duration_days must be a positive number")
            elif duration > 30:
                warnings.append("Duration longer than 30 days may take significant time")
        
        # Validate grid resolution
        if 'grid_resolution' in parameters:
            resolution = parameters['grid_resolution']
            if not isinstance(resolution, (int, float)) or resolution <= 0:
                errors.append("grid_resolution must be a positive number")
            elif resolution < 0.01:
                warnings.append("Very fine grid resolution may cause performance issues")
            elif resolution > 1.0:
                warnings.append("Coarse grid resolution may reduce accuracy")
        
        is_valid = len(errors) == 0
        
        result = {
            'valid': is_valid,
            'errors': errors,
            'warnings': warnings,
            'parameters': parameters
        }
        
        if is_valid:
            logger.logger.info("Simulation parameters validated successfully", **result)
        else:
            logger.logger.warning("Simulation parameters validation failed", **result)
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {'parameters': parameters})
        raise
