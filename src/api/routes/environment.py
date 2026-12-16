"""Local and live environmental evidence, with explicit time and distance limits."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ...data_ingestion.environment import nearby

router = APIRouter(prefix="/environment")


@router.get("/nearby")
def nearby_observations(
    latitude: float = Query(..., ge=32, le=42.2),
    longitude: float = Query(..., ge=-125, le=-113.8),
    radius_km: float = Query(50, ge=1, le=100),
    live: bool = False,
    as_of: Optional[datetime] = None,
    satellite_processing_seconds: int = Query(0, ge=0, le=1800),
):
    """Archive examples are historical. For current feeds request live=true without as_of."""
    try:
        return nearby(latitude, longitude, radius_km, live, as_of, satellite_processing_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
