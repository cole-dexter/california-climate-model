"""Station observations and satellite detections near a California point."""

from fastapi import APIRouter, Query

from ...data_ingestion.field_observations import field_observations

router = APIRouter(prefix="/field-observations")


@router.get("")
def observations(
    latitude: float = Query(..., ge=32, le=42.2),
    longitude: float = Query(..., ge=-125, le=-113.8),
    radius_km: float = Query(75, ge=1, le=100),
    live: bool = False,
):
    """Return station measurements and VIIRS pixel centers. Archived ages use the archive timestamp."""
    return field_observations(latitude, longitude, radius_km, live)
