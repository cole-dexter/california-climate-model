"""Experimental station-day wildfire discovery probabilities and historical replays."""

import csv
import gzip
import hashlib
import json
import math
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..utils.config import config

router = APIRouter(prefix="/occurrence")
SCOPE = (
    "At least one WFIGS wildfire discovery on the Pacific date within 40 km "
    "for which this station is the nearest in the network."
)
UNITS = {"risk_score": "0–1", "vpd_kpa": "kPa", "wind_ms": "m/s", "rain_7d_mm": "mm"}
INTERVAL = "Approximate 95% interval for the fitted probability, conditional on the station and supplied weather."
LAG = timedelta(days=2)


def _sigmoid(logit):
    return 1.0 / (1.0 + math.exp(-logit))


def predict_occurrence(
    station_id: str,
    target_date: date,
    weather_date: date,
    *,
    risk_score: float,
    vpd_kpa: float,
    wind_ms: float,
    rain_7d_mm: float,
    model: dict,
) -> dict:
    """Predict a report from D−2 station observations. No clock, database, or network access.

    Use the daily v2.4 risk score, high-temperature/minimum-RH VPD proxy in kPa,
    maximum sustained wind in m/s, and seven-day precipitation through D−2 in mm.
    """
    if type(target_date) is not date or type(weather_date) is not date or target_date - weather_date != LAG:
        raise ValueError("Use Pacific calendar dates with weather exactly two days before the target")
    if target_date <= date.fromisoformat(model["training_end"]) or target_date.month == 12:
        raise ValueError("Use January through November after the training period")
    if not isinstance(station_id, str):
        raise ValueError("Use a four-letter station identifier")
    station_id = station_id.upper()
    group = model["groups"].get(f"{station_id}_{target_date.month}")
    if group is None:
        raise ValueError("Unsupported station or calendar month")
    weather = {"risk_score": risk_score, "vpd_kpa": vpd_kpa, "wind_ms": wind_ms, "rain_7d_mm": rain_7d_mm}
    z = []
    for key in model["features"]:
        value = weather[key]
        low, high = model["limits"][key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (float, int))
            or not math.isfinite(value)
            or not low <= value <= high
        ):
            raise ValueError(f"{key} must be within [{low:.6g}, {high:.6g}] {UNITS[key]} as observed in training")
        z.append((value - model["mean"][key]) / model["scale"][key])

    # The intercept and weather slopes already incorporate the calibration transform.
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    logit = group["intercept"] + dot(z, model["coefficients"])
    variance = (
        group["variance"] + 2 * dot(z, group["covariance"]) + dot(z, [dot(z, row) for row in model["covariance"]])
    )
    margin = 1.96 * math.sqrt(max(0.0, variance))
    return {
        "model_version": model["model_version"],
        "training_end": model["training_end"],
        "scope": SCOPE,
        "station_id": station_id,
        "target_date": target_date.isoformat(),
        "weather_date": weather_date.isoformat(),
        "weather": weather,
        "units": dict(UNITS),
        "lag_days": LAG.days,
        "radius_km": 40,
        "probability": _sigmoid(logit),
        "lower": _sigmoid(logit - margin),
        "upper": _sigmoid(logit + margin),
        "interval": INTERVAL,
        "use": "Experimental. The fit can overpredict report frequency and cannot estimate personal safety.",
        "baseline_probability": _sigmoid(group["baseline"]),
    }


def load_model(directory: Optional[Path] = None) -> dict:
    """Load portable, calibrated JSON coefficients. No estimator deserialization."""
    directory = directory or config.data_dir / "occurrence"
    model = json.loads((directory / "model.json").read_text(encoding="utf-8"))
    if model["features"] != list(UNITS) or len(model["coefficients"]) != len(UNITS) or not model["groups"]:
        raise ValueError("Invalid occurrence model")
    return model


@lru_cache(maxsize=1)
def _artifacts(directory: Path):
    evaluation = json.loads((directory / "evaluation.json").read_text(encoding="utf-8"))
    for filename in ("model.json", "stations.csv"):
        if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != evaluation["sha256"][filename]:
            raise ValueError("Mismatched occurrence artifacts")
    model = load_model(directory)
    with (directory / "stations.csv").open(encoding="utf-8") as stream:
        sites = {
            "K" + s["station"]: {
                "station_id": "K" + s["station"],
                "name": s["name"],
                "latitude": float(s["lat"]),
                "longitude": float(s["lon"]),
            }
            for s in csv.DictReader(stream)
        }
    return model, sites, evaluation


@lru_cache(maxsize=1)
def _load(directory: Path):
    model, sites, evaluation = _artifacts(directory)
    if (
        hashlib.sha256((directory / "holdout.csv.gz").read_bytes()).hexdigest()
        != evaluation["sha256"]["holdout.csv.gz"]
    ):
        raise ValueError("Mismatched occurrence holdout")
    rows = {}
    with gzip.open(directory / "holdout.csv.gz", "rt", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            rows.setdefault(row["station_id"], {})[row["day"]] = row
    if sum(map(len, rows.values())) != evaluation["metrics"]["n"]:
        raise ValueError("Incomplete occurrence archive")
    stations = []
    for sid, data in sorted(rows.items()):
        days = sorted(data)
        stations.append({**sites[sid], "first_date": days[0], "last_date": days[-1], "available_dates": days})
    summary = {
        **{
            key: model[key]
            for key in (
                "model_version",
                "training_start",
                "training_end",
                "training_days",
                "training_events",
                "calibration",
                "limits",
            )
        },
        "scope": SCOPE,
        "lag_days": LAG.days,
        "radius_km": 40,
        "interval": INTERVAL,
        "units": UNITS,
        "stations": stations,
        **evaluation,
    }
    return model, summary, rows, sites


def _archive(loader=_load):
    try:
        return loader(config.data_dir / "occurrence")
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(503, "Occurrence model or observations unavailable") from exc


@router.get("/summary")
def get_occurrence_summary():
    """Available dates and held-out year metrics for the archived station-day predictions."""
    return _archive()[1]


@router.get("/outlook")
def get_occurrence_outlook(
    station_id: str = "KRDD", target_date: Annotated[Optional[date], Query(alias="date")] = None
):
    """Replay an eligible target day, defaulting to the last archived date at Redding."""
    model, summary, rows, sites = _archive()
    sid = station_id.upper()
    if sid not in rows:
        raise HTTPException(422, "No eligible holdout observations for this station")
    day = target_date.isoformat() if target_date else max(rows[sid])
    if not summary["holdout_start"] <= day <= summary["holdout_end"]:
        raise HTTPException(422, "Date outside the archived holdout")
    row = rows[sid].get(day)
    if not row:
        raise HTTPException(404, "No eligible weather history for this station and day")
    try:
        result = predict_occurrence(
            sid,
            date.fromisoformat(day),
            date.fromisoformat(row["weather_day"]),
            model=model,
            **{key: float(row[key]) for key in UNITS},
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    result["weather"].update(temp_max_c=float(row["temp_c"]), rh_min_pct=float(row["min_rh"]))
    result["units"].update(temp_max_c="°C", rh_min_pct="%")
    reports = int(row["reports"])
    return {**result, **sites[sid], "status": "historical", "reports": reports, "observed": reports > 0}


class OccurrenceInputs(BaseModel):
    """Daily observations at one of the model stations. Supply Pacific calendar dates."""

    model_config = ConfigDict(extra="forbid")
    station_id: str = Field(description="Four-letter ICAO station identifier, e.g. KRDD")
    target_date: date
    weather_date: date
    risk_score: float = Field(strict=True, description="v2.4 daily risk score on weather date, 0–1")
    vpd_kpa: float = Field(strict=True, description="VPD proxy from daily high and minimum RH, kPa")
    wind_ms: float = Field(strict=True, description="Maximum non-gust wind speed, m/s")
    rain_7d_mm: float = Field(strict=True, description="Seven-day precipitation ending on weather date, mm")


@router.post("/predict")
def post_occurrence(inputs: OccurrenceInputs):
    """Forecast from supplied data without fetching weather or consulting reported outcomes."""
    model, sites, _ = _archive(_artifacts)
    try:
        result = predict_occurrence(**inputs.model_dump(), model=model)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**result, **sites[result["station_id"]], "status": "forecast"}
