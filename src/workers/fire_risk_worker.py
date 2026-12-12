"""
Celery worker for distributed wildfire risk assessment and Rothermel spread tasks.
"""

import time
import traceback
from datetime import datetime
from typing import Dict, Any, List, Optional
import numpy as np

from .celery_app import celery_app
from ..fire_risk.fire_risk_engine import FireRiskEngine
from ..climate.weather_engine import WeatherSimulationEngine
from ..climate.models import GeographicPoint, AtmosphericConditions
from ..utils.logging import ClimateModelLogger


def _run_single_assessment(
    fire_engine: FireRiskEngine,
    point_data: Dict[str, Any],
    conditions_data: Dict[str, Any],
    days_since_rain: int = 14,
    seasonal_precipitation: float = 150.0,
) -> Dict[str, Any]:
    """Internal helper to run a single fire risk assessment and serialize it."""
    point = GeographicPoint(
        latitude=point_data["lat"],
        longitude=point_data["lon"],
        elevation=point_data.get("elevation", 0.0),
    )
    conditions = AtmosphericConditions(
        temperature=conditions_data["temperature"],
        humidity=conditions_data["humidity"],
        pressure=conditions_data["pressure"],
        wind_speed=conditions_data["wind_speed"],
        wind_direction=conditions_data["wind_direction"],
        precipitation=conditions_data["precipitation"],
        cloud_cover=conditions_data["cloud_cover"],
        visibility=conditions_data["visibility"],
        uv_index=conditions_data["uv_index"],
    )
    assessment = fire_engine.assess_fire_risk(
        point, conditions, days_since_rain, seasonal_precipitation
    )

    indices_dict = None
    if assessment.fire_indices is not None:
        idx = assessment.fire_indices
        indices_dict = {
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

    return {
        "location": {
            "lat": assessment.location.latitude,
            "lon": assessment.location.longitude,
            "elevation": assessment.location.elevation,
        },
        "assessment_time": assessment.assessment_time.isoformat(),
        "vegetation_type": assessment.vegetation_type,
        "risk_level": assessment.risk_level.value,
        "risk_score": assessment.risk_score,
        "ml_risk_score": assessment.ml_risk_score,
        "confidence": assessment.confidence,
        "fire_indices": indices_dict,
        "risk_factors": {
            "temperature": assessment.risk_factors.temperature,
            "humidity": assessment.risk_factors.humidity,
            "wind_speed": assessment.risk_factors.wind_speed,
            "precipitation": assessment.risk_factors.precipitation,
            "fuel_moisture": assessment.risk_factors.fuel_moisture,
            "vegetation_density": assessment.risk_factors.vegetation_density,
            "slope_angle": assessment.risk_factors.slope_angle,
            "aspect": assessment.risk_factors.aspect,
            "elevation": assessment.risk_factors.elevation,
            "drought_index": assessment.risk_factors.drought_index,
        },
        "recommendations": assessment.recommendations,
    }


@celery_app.task(bind=True, name="src.workers.fire_risk_worker.assess_fire_risk")
def assess_fire_risk(
    self,
    point_data: Dict[str, Any],
    conditions_data: Dict[str, Any],
    days_since_rain: int = 14,
    seasonal_precipitation: float = 150.0,
) -> Dict[str, Any]:
    """Assess wildfire risk for a specific location and atmospheric conditions."""
    logger = ClimateModelLogger("fire_risk_worker")
    try:
        self.update_state(state="PROGRESS", meta={"status": "Running fire risk assessment..."})
        fire_engine = FireRiskEngine()
        return _run_single_assessment(
            fire_engine, point_data, conditions_data, days_since_rain, seasonal_precipitation
        )
    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "point_data": point_data})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(bind=True, name="src.workers.fire_risk_worker.batch_fire_risk_assessment")
def batch_fire_risk_assessment(self, assessment_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Run fire risk assessment for multiple locations in batch without nested .get() deadlocks."""
    logger = ClimateModelLogger("fire_risk_worker")
    t0 = time.perf_counter()
    results: List[Dict[str, Any]] = []

    try:
        fire_engine = FireRiskEngine()
        total = len(assessment_data)
        for i, data in enumerate(assessment_data):
            self.update_state(
                state="PROGRESS",
                meta={
                    "status": f"Processing assessment {i + 1}/{total}",
                    "progress": round((i / max(total, 1)) * 100.0, 1),
                },
            )
            results.append(
                _run_single_assessment(
                    fire_engine,
                    data["point_data"],
                    data["conditions_data"],
                    data.get("days_since_rain", 14),
                    data.get("seasonal_precipitation", 150.0),
                )
            )
        elapsed = round(time.perf_counter() - t0, 3)
        logger.log_simulation_complete(
            f"batch_fire_risk_{total}", elapsed, {"assessments_processed": len(results)}
        )
        return results
    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "assessments_count": len(assessment_data)})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(bind=True, name="src.workers.fire_risk_worker.predict_fire_spread")
def predict_fire_spread(
    self,
    ignition_point_data: Dict[str, Any],
    conditions_data: Dict[str, Any],
    vegetation_type: str,
    time_hours: float = 24.0,
    days_since_rain: int = 14,
    month: int = 9,
) -> Dict[str, Any]:
    """Predict elliptical Rothermel fire spread from an ignition point."""
    logger = ClimateModelLogger("fire_risk_worker")
    try:
        self.update_state(state="PROGRESS", meta={"status": "Calculating Rothermel fire spread..."})
        ignition_point = GeographicPoint(
            latitude=ignition_point_data["lat"],
            longitude=ignition_point_data["lon"],
            elevation=ignition_point_data.get("elevation", 0.0),
        )
        conditions = AtmosphericConditions(**conditions_data)
        fire_engine = FireRiskEngine()
        spread = fire_engine.predict_fire_spread(
            ignition_point, conditions, vegetation_type, time_hours, days_since_rain=days_since_rain, month=month,
        )
        ignition_point = spread["ignition_point"]
        spread["ignition_point"] = {
            "lat": ignition_point.latitude,
            "lon": ignition_point.longitude,
            "elevation": ignition_point.elevation,
        }
        spread["prediction_time"] = datetime.now().isoformat()
        return spread
    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "ignition_point": ignition_point_data})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise


@celery_app.task(name="src.workers.fire_risk_worker.assess_fire_risk_hourly")
def assess_fire_risk_hourly() -> Dict[str, Any]:
    """Periodic hourly fire risk assessment across key California WUI stations."""
    logger = ClimateModelLogger("fire_risk_worker")
    weather_engine = WeatherSimulationEngine()
    fire_engine = FireRiskEngine()
    now = datetime.now()

    stations = weather_engine.load_weather_stations()
    summaries = []
    red_flag_count = 0

    for st in stations:
        pt = GeographicPoint(st["latitude"], st["longitude"], st.get("elevation", 0.0))
        cond = weather_engine.simulate_weather_conditions(pt, now)
        assessment = fire_engine.assess_fire_risk(pt, cond)
        if assessment.fire_indices and assessment.fire_indices.red_flag_warning:
            red_flag_count += 1
        summaries.append({
            "station_id": st["station_id"],
            "risk_level": assessment.risk_level.value,
            "risk_score": assessment.risk_score,
            "fwi": assessment.fire_indices.fwi if assessment.fire_indices else None,
        })

    logger.logger.info(
        "Hourly fire risk assessment completed",
        locations_assessed=len(summaries),
        red_flag_alerts=red_flag_count,
    )
    return {
        "status": "success",
        "locations_assessed": len(summaries),
        "red_flag_alerts": red_flag_count,
        "summaries": summaries,
        "timestamp": now.isoformat(),
    }


@celery_app.task(bind=True, name="src.workers.fire_risk_worker.generate_fire_risk_map")
def generate_fire_risk_map(
    self,
    bounds: Dict[str, float],
    resolution: float = 0.25,
    conditions_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate a spatial fire risk map across a specified bounding box."""
    logger = ClimateModelLogger("fire_risk_worker")
    try:
        self.update_state(state="PROGRESS", meta={"status": "Generating fire risk map..."})
        lats = np.arange(bounds["south"], bounds["north"] + 1e-9, resolution)
        lons = np.arange(bounds["west"], bounds["east"] + 1e-9, resolution)

        fire_engine = FireRiskEngine()
        weather_engine = WeatherSimulationEngine()
        now = datetime.now()

        risk_data: List[Dict[str, Any]] = []
        total_points = len(lats) * len(lons)
        idx = 0

        for lat in lats:
            for lon in lons:
                idx += 1
                if idx % 100 == 0:
                    self.update_state(
                        state="PROGRESS",
                        meta={
                            "status": f"Processing point {idx}/{total_points}",
                            "progress": round((idx / max(total_points, 1)) * 100.0, 1),
                        },
                    )
                lat_f, lon_f = round(float(lat), 4), round(float(lon), 4)
                elev = weather_engine._estimate_elevation(lat_f, lon_f)
                pt = GeographicPoint(lat_f, lon_f, elev)
                cond = (
                    AtmosphericConditions(**conditions_data)
                    if conditions_data is not None
                    else weather_engine.simulate_weather_conditions(pt, now)
                )
                assessment = fire_engine.assess_fire_risk(pt, cond)
                risk_data.append({
                    "lat": lat_f,
                    "lon": lon_f,
                    "elevation_m": round(elev, 1),
                    "risk_score": assessment.risk_score,
                    "risk_level": assessment.risk_level.value,
                    "fwi": assessment.fire_indices.fwi if assessment.fire_indices else None,
                    "red_flag_warning": (
                        assessment.fire_indices.red_flag_warning
                        if assessment.fire_indices
                        else False
                    ),
                })

        return {
            "bounds": bounds,
            "resolution": resolution,
            "total_points": len(risk_data),
            "risk_data": risk_data,
            "generation_time": now.isoformat(),
        }
    except Exception as exc:
        logger.log_error(exc, {"task_id": self.request.id, "bounds": bounds})
        self.update_state(
            state="FAILURE",
            meta={"error": str(exc), "traceback": traceback.format_exc()},
        )
        raise
