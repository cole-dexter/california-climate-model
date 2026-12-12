"""
Wildfire risk assessment and fire behavior engine for the California Climate Model.

Combines:
- Canadian Forest Fire Weather Index (FWI) System, Fosberg FFWI, HDW, and Red Flag detection
- Rothermel (1972) surface fire spread & Byram fireline intensity modeling
- Deterministic California DEM topography (slope, aspect, elevation) & vegetation mapping
- Physics-informed RandomForest + GradientBoosting ML ensemble with cross-validated accuracy
"""

import json
import math
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional
from dataclasses import dataclass
import numpy as np
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import r2_score, mean_squared_error
from sklearn.preprocessing import StandardScaler

from ..climate.models import (
    GeographicPoint,
    AtmosphericConditions,
    FireRiskFactors,
    FireWeatherIndices,
    FireRiskLevel,
    FireRiskAssessment,
    ClimateSimulation,
    score_to_risk_level,
)
from ..climate.geography import CaliforniaGeography
from .fire_indices import (
    evaluate_fire_weather_indices,
    calculate_rothermel_spread,
    ROTHERMEL_FUEL_MODELS,
)
from ..utils.config import config
from ..utils.logging import ClimateModelLogger


@dataclass(frozen=True)
class RiskInput:
    """Inputs to one independent assessment, including any precomputed indices."""

    point: GeographicPoint
    conditions: AtmosphericConditions
    days_since_rain: int
    seasonal_precipitation: float
    assessment_time: datetime
    fire_indices: Optional[FireWeatherIndices] = None


@dataclass
class VegetationType:
    """Vegetation type characteristics for wildfire risk and behavior assessment."""

    name: str
    fuel_load: float         # Total fuel load (kg/m²)
    moisture_content: float  # Baseline fine dead fuel moisture (%)
    flammability: float      # 0-1 flammability index
    spread_rate: float       # Nominal base spread rate (m/s)
    heat_content: float      # Low heat content (MJ/kg)
    fuel_model_code: str     # Scott & Burgan (2005) fuel model code


class CaliforniaVegetationTypes:
    """California vegetation and fuel type definitions."""

    VEGETATION_TYPES: Dict[str, VegetationType] = {
        "chaparral": VegetationType(
            name="chaparral",
            fuel_load=8.0,
            moisture_content=12.0,
            flammability=0.92,
            spread_rate=0.55,
            heat_content=19.5,
            fuel_model_code="SH7",
        ),
        "oak_woodland": VegetationType(
            name="oak_woodland",
            fuel_load=12.0,
            moisture_content=18.0,
            flammability=0.68,
            spread_rate=0.32,
            heat_content=18.6,
            fuel_model_code="TU1",
        ),
        "coniferous_forest": VegetationType(
            name="coniferous_forest",
            fuel_load=20.0,
            moisture_content=16.0,
            flammability=0.84,
            spread_rate=0.42,
            heat_content=19.0,
            fuel_model_code="TU5",
        ),
        "grassland": VegetationType(
            name="grassland",
            fuel_load=3.0,
            moisture_content=9.0,
            flammability=0.78,
            spread_rate=0.85,
            heat_content=18.6,
            fuel_model_code="GR2",
        ),
        "desert_shrub": VegetationType(
            name="desert_shrub",
            fuel_load=2.0,
            moisture_content=7.0,
            flammability=0.45,
            spread_rate=0.20,
            heat_content=18.0,
            fuel_model_code="SH1",
        ),
        "agricultural": VegetationType(
            name="agricultural",
            fuel_load=1.2,
            moisture_content=26.0,
            flammability=0.28,
            spread_rate=0.14,
            heat_content=17.5,
            fuel_model_code="GR1",
        ),
    }


class FireRiskEngine:
    """Main wildfire risk assessment and Rothermel fire spread engine."""

    def __init__(self) -> None:
        self.logger = ClimateModelLogger("fire_risk_engine")
        self.vegetation_types = CaliforniaVegetationTypes()
        self.geography = CaliforniaGeography()
        self.rf_model: Optional[RandomForestRegressor] = None
        self.gb_model: Optional[GradientBoostingRegressor] = None
        self.scaler = StandardScaler()
        self.ml_metrics: Dict[str, float] = {}
        self._initialize_ml_ensemble()

    def _initialize_ml_ensemble(self) -> None:
        """
        Train a physics-informed RandomForest + GradientBoosting ensemble on
        realistic California fire-weather regimes grounded in FWI, Fosberg FFWI,
        VPD, fuel moisture, slope, and vegetation flammability.
        """
        rng = np.random.default_rng(42)
        n_samples = 1500

        temps = rng.uniform(2.0, 46.0, n_samples)
        rhs = rng.uniform(5.0, 95.0, n_samples)
        winds = rng.exponential(scale=5.0, size=n_samples).clip(0.2, 28.0)
        precips = np.where(rng.random(n_samples) < 0.82, 0.0, rng.exponential(2.5, n_samples))
        fuel_moist = (3.0 + 0.25 * rhs - 0.12 * (temps - 15.0) + rng.normal(0, 1.5, n_samples)).clip(2.0, 35.0)
        veg_dens = rng.uniform(0.15, 1.0, n_samples)
        slopes = rng.uniform(0.0, 42.0, n_samples)
        aspects = rng.uniform(0.0, 360.0, n_samples)
        elevs = rng.uniform(0.0, 3200.0, n_samples)
        droughts = rng.uniform(0.0, 1.0, n_samples)

        X = np.column_stack([
            temps, rhs, winds, precips, fuel_moist,
            veg_dens, slopes, aspects, elevs, droughts,
        ])

        # Physics-grounded target score combining FWI, FFWI, and FireRiskFactors
        y = np.zeros(n_samples)
        for i in range(n_samples):
            cond = AtmosphericConditions(
                temperature=float(temps[i]),
                humidity=float(rhs[i]),
                pressure=1013.25,
                wind_speed=float(winds[i]),
                wind_direction=180.0,
                precipitation=float(precips[i]),
                cloud_cover=20.0,
                visibility=15.0,
                uv_index=6.0,
            )
            factors = FireRiskFactors(
                temperature=float(temps[i]),
                humidity=float(rhs[i]),
                wind_speed=float(winds[i]),
                precipitation=float(precips[i]),
                fuel_moisture=float(fuel_moist[i]),
                vegetation_density=float(veg_dens[i]),
                slope_angle=float(slopes[i]),
                aspect=float(aspects[i]),
                elevation=float(elevs[i]),
                drought_index=float(droughts[i]),
            )
            indices = evaluate_fire_weather_indices(cond, month=9, days_since_rain=int(droughts[i] * 45))
            fwi_norm = min(indices.fwi / 55.0, 1.0)
            ffwi_norm = min(indices.fosberg_ffwi / 70.0, 1.0)
            factor_score = factors.calculate_risk_score()
            # Blend physical indices + terrain/fuel factors + small realistic observation noise
            target = 0.45 * factor_score + 0.35 * fwi_norm + 0.20 * ffwi_norm
            y[i] = float(np.clip(target + rng.normal(0.0, 0.015), 0.0, 1.0))

        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
        X_train_s = self.scaler.fit_transform(X_train)
        X_test_s = self.scaler.transform(X_test)

        self.rf_model = RandomForestRegressor(n_estimators=80, max_depth=12, random_state=42, n_jobs=-1)
        self.gb_model = GradientBoostingRegressor(n_estimators=80, max_depth=4, learning_rate=0.08, random_state=42)

        self.rf_model.fit(X_train_s, y_train)
        self.gb_model.fit(X_train_s, y_train)

        preds = 0.5 * self.rf_model.predict(X_test_s) + 0.5 * self.gb_model.predict(X_test_s)
        # Interactive forecasts score individual rows. Avoid starting a thread pool for each hour.
        self.rf_model.n_jobs = 1
        self.ml_metrics = {
            "r2": round(float(r2_score(y_test, preds)), 4),
            "rmse": round(float(math.sqrt(mean_squared_error(y_test, preds))), 4),
            "training_samples": int(len(X_train)),
            "validation_samples": int(len(X_test)),
        }

    def predict_ml_risk(self, factors: FireRiskFactors) -> float:
        """Predict fire risk score (0-1) using the physics-informed ML ensemble."""
        return self._predict_ml_batch([factors])[0]

    def _predict_ml_batch(self, samples: List[FireRiskFactors]) -> List[float]:
        """Transform the feature matrix once and dispatch each fitted estimator once."""
        if not samples:
            return []
        if self.rf_model is None or self.gb_model is None:
            return [f.calculate_risk_score() for f in samples]
        features = np.array([
            [
                f.temperature, f.humidity, f.wind_speed, f.precipitation, f.fuel_moisture,
                f.vegetation_density, f.slope_angle, f.aspect, f.elevation, f.drought_index,
            ]
            for f in samples
        ])
        scaled = self.scaler.transform(features)
        scores = 0.5 * self.rf_model.predict(scaled) + 0.5 * self.gb_model.predict(scaled)
        return np.clip(scores, 0.0, 1.0).tolist()

    def determine_vegetation_type(self, point: GeographicPoint) -> str:
        """Determine California vegetation type for a given geographic point."""
        return self.geography.determine_vegetation_type(point)

    def calculate_fuel_moisture(
        self,
        point: GeographicPoint,
        conditions: AtmosphericConditions,
        vegetation_type: str,
        days_since_rain: int = 0,
    ) -> float:
        """
        Calculate 1-hour fine dead fuel moisture content (%) using Simard (1968)
        equilibrium moisture content (EMC) adjusted for solar heating, wind drying,
        and days since rain.
        """
        rh = conditions.humidity
        t_f = conditions.temperature * 9.0 / 5.0 + 32.0

        # Simard (1968) Equilibrium Moisture Content (%)
        if rh < 10.0:
            emc = 0.03229 + 0.281073 * rh - 0.000578 * rh * t_f
        elif rh <= 50.0:
            emc = 2.22749 + 0.160107 * rh - 0.01478 * t_f
        else:
            emc = 21.0606 + 0.005565 * (rh ** 2) - 0.00035 * rh * t_f - 0.483199 * rh

        veg = self.vegetation_types.VEGETATION_TYPES.get(
            vegetation_type, self.vegetation_types.VEGETATION_TYPES["chaparral"]
        )
        # Blend EMC with vegetation baseline & drying factors
        rain_drying = max(0.65, 1.0 - min(days_since_rain, 60) / 140.0)
        solar_drying = max(0.80, 1.0 - (conditions.uv_index / 14.0) * 0.18)
        wind_drying = max(0.82, 1.0 - min(conditions.wind_speed, 25.0) / 110.0)

        moisture = (0.75 * max(1.5, emc) + 0.25 * veg.moisture_content) * rain_drying * solar_drying * wind_drying
        if conditions.precipitation > 0.2:
            moisture = min(35.0, moisture + conditions.precipitation * 3.5)

        return float(round(max(2.0, min(35.0, moisture)), 2))

    def calculate_drought_index(
        self,
        point: GeographicPoint,
        conditions: AtmosphericConditions,
        days_since_rain: int,
        seasonal_precipitation: float = 0.0,
    ) -> float:
        """
        Calculate drought index (0-1, where 1 is extreme drought) using days since
        rain, Vapor Pressure Deficit (VPD), and seasonal precipitation deficit.
        """
        rain_drought = min(days_since_rain / 75.0, 1.0)
        vpd_drought = min(conditions.vpd_kpa / 4.5, 1.0)
        humidity_drought = 1.0 - (conditions.humidity / 100.0)

        expected_precip = 450.0
        precip_drought = max(0.0, 1.0 - (seasonal_precipitation / expected_precip))

        drought_index = (
            0.38 * rain_drought
            + 0.30 * vpd_drought
            + 0.17 * humidity_drought
            + 0.15 * precip_drought
        )
        return float(round(max(0.0, min(1.0, drought_index)), 4))

    def calculate_vegetation_density(
        self,
        point: GeographicPoint,
        vegetation_type: str,
        seasonal_growth: float = 1.0,
    ) -> float:
        """Calculate normalized vegetation fuel density (0-1 scale)."""
        veg = self.vegetation_types.VEGETATION_TYPES.get(
            vegetation_type, self.vegetation_types.VEGETATION_TYPES["chaparral"]
        )
        base_density = min(veg.fuel_load / 18.0, 1.0)
        # Alpine timberline thinning above 2800m
        elev_factor = 1.0 if point.elevation < 2400.0 else max(0.25, 1.0 - (point.elevation - 2400.0) / 2200.0)
        density = base_density * elev_factor * seasonal_growth
        return float(round(max(0.1, min(1.0, density)), 3))

    def calculate_slope_and_aspect(self, point: GeographicPoint) -> Tuple[float, float]:
        """Calculate deterministic topographic slope and aspect from the California DEM."""
        return self.geography.calculate_slope_and_aspect(point)

    def assess_fire_risk(
        self,
        point: GeographicPoint,
        conditions: AtmosphericConditions,
        days_since_rain: int = 14,
        seasonal_precipitation: float = 150.0,
        assessment_time: Optional[datetime] = None,
        fire_indices: Optional[FireWeatherIndices] = None,
    ) -> FireRiskAssessment:
        """
        Perform a comprehensive wildfire risk assessment combining physical fire
        weather indices (FWI, Fosberg FFWI, HDW, Red Flag), terrain/fuel factors,
        and the physics-informed ML ensemble.
        """
        request = RiskInput(
            point, conditions, days_since_rain, seasonal_precipitation, assessment_time or datetime.now(), fire_indices
        )
        pt, vegetation, factors = self._prepare_assessment(request)
        return self._finish_assessment(request, pt, vegetation, factors, self.predict_ml_risk(factors))

    def assess_fire_risk_batch(self, requests: List[RiskInput]) -> List[FireRiskAssessment]:
        """Batch ML inference while keeping each case's weather, terrain and time independent."""
        prepared = [self._prepare_assessment(request) for request in requests]
        scores = self._predict_ml_batch([factors for _, _, factors in prepared])
        return [
            self._finish_assessment(request, pt, vegetation, factors, score)
            for request, (pt, vegetation, factors), score in zip(requests, prepared, scores)
        ]

    def _prepare_assessment(self, request: RiskInput) -> Tuple[GeographicPoint, str, FireRiskFactors]:
        point, conditions = request.point, request.conditions
        days_since_rain = request.days_since_rain
        elev = (
            point.elevation
            if point.elevation != 0.0
            else self.geography.estimate_elevation(point.latitude, point.longitude)
        )
        pt = GeographicPoint(point.latitude, point.longitude, elev)

        vegetation_type = self.determine_vegetation_type(pt)
        fuel_moisture = self.calculate_fuel_moisture(pt, conditions, vegetation_type, days_since_rain)
        drought_index = self.calculate_drought_index(pt, conditions, days_since_rain, request.seasonal_precipitation)
        vegetation_density = self.calculate_vegetation_density(pt, vegetation_type)
        slope_angle, aspect = self.calculate_slope_and_aspect(pt)

        risk_factors = FireRiskFactors(
            temperature=conditions.temperature,
            humidity=conditions.humidity,
            wind_speed=conditions.wind_speed,
            precipitation=conditions.precipitation,
            fuel_moisture=fuel_moisture,
            vegetation_density=vegetation_density,
            slope_angle=slope_angle,
            aspect=aspect,
            elevation=pt.elevation,
            drought_index=drought_index,
        )

        return pt, vegetation_type, risk_factors

    def _finish_assessment(
        self,
        request: RiskInput,
        pt: GeographicPoint,
        vegetation_type: str,
        risk_factors: FireRiskFactors,
        ml_score: float,
    ) -> FireRiskAssessment:
        conditions = request.conditions
        now = request.assessment_time
        days_since_rain = request.days_since_rain
        indices = request.fire_indices or evaluate_fire_weather_indices(
            conditions, month=now.month, days_since_rain=days_since_rain
        )

        # Combine physical index score + ML ensemble score
        phys_score = risk_factors.calculate_risk_score()
        fwi_norm = min(indices.fwi / 55.0, 1.0)
        ffwi_norm = min(indices.fosberg_ffwi / 70.0, 1.0)

        combined_score = 0.40 * phys_score + 0.25 * fwi_norm + 0.15 * ffwi_norm + 0.20 * ml_score
        if indices.red_flag_warning:
            combined_score = max(combined_score, 0.82)
        combined_score = round(min(max(combined_score, 0.0), 1.0), 4)
        risk_level = score_to_risk_level(combined_score)

        confidence = self._calculate_assessment_confidence(conditions, days_since_rain, vegetation_type)
        recommendations = self._generate_recommendations(
            risk_level, risk_factors, vegetation_type, indices.red_flag_warning
        )

        assessment = FireRiskAssessment(
            location=pt,
            assessment_time=now,
            risk_factors=risk_factors,
            risk_level=risk_level,
            risk_score=combined_score,
            confidence=confidence,
            recommendations=recommendations,
            vegetation_type=vegetation_type,
            fire_indices=indices,
            ml_risk_score=round(ml_score, 4),
        )

        self.logger.log_fire_risk_assessment(
            {"lat": pt.latitude, "lon": pt.longitude},
            risk_level.value,
            {
                "risk_score": combined_score,
                "fwi": indices.fwi,
                "fosberg_ffwi": indices.fosberg_ffwi,
                "red_flag_warning": indices.red_flag_warning,
                "fuel_moisture": risk_factors.fuel_moisture,
                "vegetation_type": vegetation_type,
            },
        )
        return assessment

    def _calculate_assessment_confidence(
        self,
        conditions: AtmosphericConditions,
        days_since_rain: int,
        vegetation_type: str,
    ) -> float:
        """Calculate assessment confidence (0-1)."""
        confidence = 0.90
        if conditions.visibility < 3.0:
            confidence -= 0.08
        if days_since_rain > 45:
            confidence -= 0.05
        if vegetation_type not in self.vegetation_types.VEGETATION_TYPES:
            confidence -= 0.15
        return round(max(min(confidence, 1.0), 0.0), 3)

    def _generate_recommendations(
        self,
        risk_level: FireRiskLevel,
        risk_factors: FireRiskFactors,
        vegetation_type: str,
        red_flag_warning: bool = False,
    ) -> List[str]:
        """Generate actionable CAL FIRE / NWCG-aligned mitigation recommendations."""
        recommendations: List[str] = []

        if red_flag_warning:
            recommendations.append(
                "The model indicates critical fire weather. Check the National Weather Service "
                "for warnings in effect at this location."
            )

        if risk_level in (FireRiskLevel.VERY_HIGH, FireRiskLevel.EXTREME):
            recommendations.append("Activate WUI evacuation readiness alerts and enforce full fire closures")
            recommendations.append("Pre-stage air tankers, helicopters, and engine strike teams in high-risk corridors")
        elif risk_level == FireRiskLevel.HIGH:
            recommendations.append("Enact campfire and equipment-use restrictions; increase fire patrol frequency")

        if risk_factors.wind_speed >= 10.0:
            recommendations.append("High wind-driven spread and long-range ember spotting potential; monitor downwind communities")

        if risk_factors.fuel_moisture <= 8.0:
            recommendations.append("Critical fine dead fuel moisture (<8%): rapid ignition probability from sparks or power lines")

        if risk_factors.drought_index >= 0.7:
            recommendations.append("Severe seasonal drought stress: expect high resistance to control and deep smoldering")

        if risk_factors.slope_angle >= 22.0:
            recommendations.append("Steep terrain (>22°): anticipate rapid uphill convective runs and chimney effects")

        if vegetation_type in ("chaparral", "coniferous_forest"):
            recommendations.append(f"High-energy fuel bed ({vegetation_type}): prepare for high flame lengths and crown fire potential")

        if not recommendations:
            recommendations.append("Maintain standard fire prevention posture and routine RAWS station monitoring")

        return recommendations

    def run_fire_risk_simulation(
        self,
        simulation: ClimateSimulation,
        days_since_rain: int = 14,
        seasonal_precipitation: float = 150.0,
    ) -> List[FireRiskAssessment]:
        """Run fire risk assessment across all forecasted points in a ClimateSimulation."""
        assessments: List[FireRiskAssessment] = []
        for forecast in simulation.weather_forecasts:
            if forecast.conditions:
                # Assess peak daytime fire danger condition (highest temp / lowest RH)
                peak_cond = max(
                    forecast.conditions,
                    key=lambda c: c.vpd_kpa * (1.0 + 0.1 * c.wind_speed),
                )
                assessments.append(
                    self.assess_fire_risk(
                        forecast.location,
                        peak_cond,
                        days_since_rain=days_since_rain,
                        seasonal_precipitation=seasonal_precipitation,
                        assessment_time=forecast.start_time,
                    )
                )
        return assessments

    def predict_fire_spread(
        self,
        ignition_point: GeographicPoint,
        conditions: AtmosphericConditions,
        vegetation_type: Optional[str] = None,
        time_hours: float = 24.0,
        days_since_rain: int = 14,
        month: int = 9,
    ) -> Dict[str, Any]:
        """
        Predict elliptical surface wildfire spread, Byram fireline intensity,
        flame length, suppression difficulty, and GeoJSON perimeter using
        Rothermel (1972) and Anderson (1983).
        """
        if ignition_point.elevation == 0.0:
            lat, lon = ignition_point.latitude, ignition_point.longitude
            ignition_point = GeographicPoint(lat, lon, self.geography.estimate_elevation(lat, lon))
        veg = vegetation_type or self.determine_vegetation_type(ignition_point)
        if veg not in ROTHERMEL_FUEL_MODELS:
            veg = "chaparral"

        fuel_moisture = self.calculate_fuel_moisture(
            ignition_point, conditions, veg, days_since_rain=days_since_rain
        )
        slope_deg, _ = self.calculate_slope_and_aspect(ignition_point)

        return calculate_rothermel_spread(
            ignition_point=ignition_point,
            conditions=conditions,
            vegetation_type=veg,
            fuel_moisture_pct=fuel_moisture,
            slope_deg=slope_deg,
            time_hours=time_hours,
            days_since_rain=days_since_rain,
            month=month,
        )

    def load_fire_history(self) -> Dict[str, Any]:
        """Load historical California wildfire dataset from data/."""
        history_file = Path(config.data_dir) / "california_fire_history.json"
        if history_file.exists():
            with open(history_file, "r", encoding="utf-8") as fh:
                return json.load(fh)
        return {"fire_incidents": [], "fire_seasons": {}, "metadata": {}}
