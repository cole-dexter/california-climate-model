"""Explicit opt-in retrieval of point context and offline model comparisons."""

from fastapi import APIRouter, HTTPException, Query

from ...climate.hazard_skill import forecast_skill
from ...data_ingestion.hazard_evidence import source_evidence

router = APIRouter(prefix="/hazard-evidence")


@router.get("/forecast-skill")
def hazard_forecast_skill() -> dict:
    """Earlier-cycle correction versus raw HRRR and same-hour persistence."""
    return forecast_skill()


@router.get("/sources")
def hazard_sources(
    latitude: float = Query(..., ge=32.0, le=42.2),
    longitude: float = Query(..., ge=-125, le=-113.8),
) -> dict:
    """Independent provider observations, forecasts and mapped context. No interpolation of missing products."""
    try:
        return source_evidence(latitude, longitude)
    except TimeoutError as exc:
        raise HTTPException(
            status_code=503, detail="Hazard sources busy. Retry shortly.", headers={"Retry-After": "10"}
        ) from exc
