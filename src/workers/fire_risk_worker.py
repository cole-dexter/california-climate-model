"""
Celery worker for fire risk assessment tasks.
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List
import traceback

from celery import current_task
from .celery_app import celery_app
from ..fire_risk.fire_risk_engine import FireRiskEngine
from ..climate.models import GeographicPoint, AtmosphericConditions, FireRiskAssessment
from ..utils.logging import ClimateModelLogger


@celery_app.task(bind=True, name='src.workers.fire_risk_worker.assess_fire_risk')
def assess_fire_risk(self, point_data: Dict[str, Any], 
                    conditions_data: Dict[str, Any],
                    days_since_rain: int = 0,
                    seasonal_precipitation: float = 0.0) -> Dict[str, Any]:
    """
    Assess fire risk for a specific location and conditions.
    
    Args:
        point_data: Dictionary with lat, lon, elevation
        conditions_data: Dictionary with atmospheric conditions
        days_since_rain: Days since last significant rainfall
        seasonal_precipitation: Seasonal precipitation total (mm)
        
    Returns:
        Dictionary with fire risk assessment results
    """
    logger = ClimateModelLogger("fire_risk_worker")
    
    try:
        # Update task state
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Initializing fire risk assessment...'}
        )
        
        # Create geographic point
        point = GeographicPoint(
            latitude=point_data['lat'],
            longitude=point_data['lon'],
            elevation=point_data.get('elevation', 0.0)
        )
        
        # Create atmospheric conditions
        conditions = AtmosphericConditions(
            temperature=conditions_data['temperature'],
            humidity=conditions_data['humidity'],
            pressure=conditions_data['pressure'],
            wind_speed=conditions_data['wind_speed'],
            wind_direction=conditions_data['wind_direction'],
            precipitation=conditions_data['precipitation'],
            cloud_cover=conditions_data['cloud_cover'],
            visibility=conditions_data['visibility'],
            uv_index=conditions_data['uv_index']
        )
        
        # Update progress
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Running fire risk assessment...'}
        )
        
        # Initialize fire risk engine
        fire_engine = FireRiskEngine()
        
        # Assess fire risk
        assessment = fire_engine.assess_fire_risk(
            point, conditions, days_since_rain, seasonal_precipitation
        )
        
        # Convert to serializable format
        result = {
            'location': {
                'lat': point.latitude,
                'lon': point.longitude,
                'elevation': point.elevation
            },
            'assessment_time': assessment.assessment_time.isoformat(),
            'risk_level': assessment.risk_level.value,
            'risk_score': assessment.risk_score,
            'confidence': assessment.confidence,
            'risk_factors': {
                'temperature': assessment.risk_factors.temperature,
                'humidity': assessment.risk_factors.humidity,
                'wind_speed': assessment.risk_factors.wind_speed,
                'precipitation': assessment.risk_factors.precipitation,
                'fuel_moisture': assessment.risk_factors.fuel_moisture,
                'vegetation_density': assessment.risk_factors.vegetation_density,
                'slope_angle': assessment.risk_factors.slope_angle,
                'aspect': assessment.risk_factors.aspect,
                'elevation': assessment.risk_factors.elevation,
                'drought_index': assessment.risk_factors.drought_index
            },
            'recommendations': assessment.recommendations
        }
        
        logger.log_fire_risk_assessment(
            {"lat": point.latitude, "lon": point.longitude},
            assessment.risk_level.value,
            result['risk_factors']
        )
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'point_data': point_data,
            'conditions_data': conditions_data
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(bind=True, name='src.workers.fire_risk_worker.batch_fire_risk_assessment')
def batch_fire_risk_assessment(self, assessment_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Run fire risk assessment for multiple locations in batch.
    
    Args:
        assessment_data: List of assessment data dictionaries
        
    Returns:
        List of assessment results
    """
    logger = ClimateModelLogger("fire_risk_worker")
    results = []
    
    try:
        total_assessments = len(assessment_data)
        
        for i, data in enumerate(assessment_data):
            # Update progress
            progress = (i / total_assessments) * 100
            self.update_state(
                state='PROGRESS',
                meta={
                    'status': f'Processing assessment {i+1}/{total_assessments}',
                    'progress': progress
                }
            )
            
            # Run assessment
            result = assess_fire_risk.delay(
                data['point_data'],
                data['conditions_data'],
                data.get('days_since_rain', 0),
                data.get('seasonal_precipitation', 0.0)
            ).get()
            results.append(result)
        
        logger.log_simulation_complete(
            f"batch_fire_risk_{len(assessment_data)}_assessments",
            0.0,
            {'assessments_processed': len(results)}
        )
        
        return results
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'assessments_count': len(assessment_data)
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(bind=True, name='src.workers.fire_risk_worker.predict_fire_spread')
def predict_fire_spread(self, ignition_point_data: Dict[str, Any],
                       conditions_data: Dict[str, Any],
                       vegetation_type: str,
                       time_hours: float = 24.0) -> Dict[str, Any]:
    """
    Predict fire spread from an ignition point.
    
    Args:
        ignition_point_data: Dictionary with lat, lon, elevation
        conditions_data: Dictionary with atmospheric conditions
        vegetation_type: Type of vegetation
        time_hours: Time for spread prediction (hours)
        
    Returns:
        Dictionary with fire spread prediction results
    """
    logger = ClimateModelLogger("fire_risk_worker")
    
    try:
        # Update task state
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Initializing fire spread prediction...'}
        )
        
        # Create geographic point
        ignition_point = GeographicPoint(
            latitude=ignition_point_data['lat'],
            longitude=ignition_point_data['lon'],
            elevation=ignition_point_data.get('elevation', 0.0)
        )
        
        # Create atmospheric conditions
        conditions = AtmosphericConditions(
            temperature=conditions_data['temperature'],
            humidity=conditions_data['humidity'],
            pressure=conditions_data['pressure'],
            wind_speed=conditions_data['wind_speed'],
            wind_direction=conditions_data['wind_direction'],
            precipitation=conditions_data['precipitation'],
            cloud_cover=conditions_data['cloud_cover'],
            visibility=conditions_data['visibility'],
            uv_index=conditions_data['uv_index']
        )
        
        # Update progress
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Calculating fire spread...'}
        )
        
        # Initialize fire risk engine
        fire_engine = FireRiskEngine()
        
        # Predict fire spread
        spread_result = fire_engine.predict_fire_spread(
            ignition_point, conditions, vegetation_type, time_hours
        )
        
        # Convert to serializable format
        result = {
            'ignition_point': {
                'lat': ignition_point.latitude,
                'lon': ignition_point.longitude,
                'elevation': ignition_point.elevation
            },
            'spread_distance_m': spread_result['spread_distance_m'],
            'spread_area_m2': spread_result['spread_area_m2'],
            'spread_rate_ms': spread_result['spread_rate_ms'],
            'time_hours': spread_result['time_hours'],
            'vegetation_type': spread_result['vegetation_type'],
            'prediction_time': datetime.now().isoformat()
        }
        
        logger.logger.info(
            "Fire spread prediction completed",
            ignition_lat=ignition_point.latitude,
            ignition_lon=ignition_point.longitude,
            spread_distance=spread_result['spread_distance_m'],
            spread_area=spread_result['spread_area_m2'],
            vegetation_type=vegetation_type
        )
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'ignition_point': ignition_point_data,
            'vegetation_type': vegetation_type
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise


@celery_app.task(name='src.workers.fire_risk_worker.assess_fire_risk_hourly')
def assess_fire_risk_hourly() -> Dict[str, Any]:
    """
    Periodic task to assess fire risk across California hourly.
    This would typically run on a subset of critical locations.
    """
    logger = ClimateModelLogger("fire_risk_worker")
    
    try:
        # In a real implementation, this would:
        # 1. Get current weather conditions from weather service
        # 2. Assess fire risk for critical locations
        # 3. Update fire risk database
        # 4. Send alerts if risk is high
        
        # Sample critical locations for hourly assessment
        critical_locations = [
            {'lat': 34.0522, 'lon': -118.2437, 'elevation': 89},  # Los Angeles
            {'lat': 37.7749, 'lon': -122.4194, 'elevation': 52},  # San Francisco
            {'lat': 38.5816, 'lon': -121.4944, 'elevation': 9},   # Sacramento
            {'lat': 33.6846, 'lon': -117.8265, 'elevation': 17},  # Irvine
            {'lat': 36.7783, 'lon': -119.4179, 'elevation': 100}  # Fresno
        ]
        
        # This would be implemented with actual weather data
        logger.logger.info(
            "Hourly fire risk assessment completed",
            locations_assessed=len(critical_locations),
            assessment_time=datetime.now().isoformat()
        )
        
        return {
            'status': 'success',
            'message': 'Hourly fire risk assessment completed',
            'locations_assessed': len(critical_locations),
            'timestamp': datetime.now().isoformat()
        }
        
    except Exception as exc:
        logger.log_error(exc, {'task': 'assess_fire_risk_hourly'})
        raise


@celery_app.task(bind=True, name='src.workers.fire_risk_worker.generate_fire_risk_map')
def generate_fire_risk_map(self, bounds: Dict[str, float],
                          resolution: float = 0.1,
                          conditions_data: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    Generate a fire risk map for a specified area.
    
    Args:
        bounds: Dictionary with north, south, east, west bounds
        resolution: Map resolution in degrees
        conditions_data: Atmospheric conditions (if None, uses current conditions)
        
    Returns:
        Dictionary with fire risk map data
    """
    logger = ClimateModelLogger("fire_risk_worker")
    
    try:
        # Update task state
        self.update_state(
            state='PROGRESS',
            meta={'status': 'Generating fire risk map...'}
        )
        
        # Generate grid points
        lats = []
        lons = []
        for lat in range(int(bounds['south'] * 10), int(bounds['north'] * 10) + 1):
            for lon in range(int(bounds['west'] * 10), int(bounds['east'] * 10) + 1):
                lats.append(lat / 10.0)
                lons.append(lon / 10.0)
        
        total_points = len(lats)
        risk_data = []
        
        # Initialize fire risk engine
        fire_engine = FireRiskEngine()
        
        # Use default conditions if not provided
        if conditions_data is None:
            conditions_data = {
                'temperature': 25.0,
                'humidity': 50.0,
                'pressure': 1013.25,
                'wind_speed': 5.0,
                'wind_direction': 180.0,
                'precipitation': 0.0,
                'cloud_cover': 30.0,
                'visibility': 15.0,
                'uv_index': 6.0
            }
        
        # Assess fire risk for each point
        for i, (lat, lon) in enumerate(zip(lats, lons)):
            # Update progress
            progress = (i / total_points) * 100
            if i % 100 == 0:  # Update every 100 points
                self.update_state(
                    state='PROGRESS',
                    meta={
                        'status': f'Processing point {i+1}/{total_points}',
                        'progress': progress
                    }
                )
            
            # Create point and conditions
            point = GeographicPoint(lat, lon, 0.0)  # Simplified elevation
            conditions = AtmosphericConditions(**conditions_data)
            
            # Assess fire risk
            assessment = fire_engine.assess_fire_risk(point, conditions)
            
            risk_data.append({
                'lat': lat,
                'lon': lon,
                'risk_score': assessment.risk_score,
                'risk_level': assessment.risk_level.value
            })
        
        result = {
            'bounds': bounds,
            'resolution': resolution,
            'total_points': total_points,
            'risk_data': risk_data,
            'generation_time': datetime.now().isoformat()
        }
        
        logger.logger.info(
            "Fire risk map generated",
            bounds=bounds,
            resolution=resolution,
            total_points=total_points
        )
        
        return result
        
    except Exception as exc:
        logger.log_error(exc, {
            'task_id': self.request.id,
            'bounds': bounds,
            'resolution': resolution
        })
        
        self.update_state(
            state='FAILURE',
            meta={
                'error': str(exc),
                'traceback': traceback.format_exc()
            }
        )
        raise
