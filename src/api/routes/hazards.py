"""HTTP contract for the experimental multi-hazard outlook."""

from typing import Literal, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ...climate.hazards import HazardRequest, outlook
from ...data_ingestion.hazard_weather import hazard_weather

router = APIRouter(prefix="/hazards")


class Indicator(BaseModel):
    level: Literal["unavailable", "low", "elevated", "high", "extreme"]
    value: Optional[float]
    label: str
    unit: str
    detail: str
    missing: list[str]
    metrics: dict[str, Optional[float]]


class Peak(Indicator):
    timestamp: str
    available_hours: int


class HazardFrame(BaseModel):
    timestamp: str
    hazards: dict[str, Indicator]


class HazardOutlook(BaseModel):
    source: str
    hourly: list[HazardFrame]
    summary: dict[str, Peak]
    limitations: list[str]


@router.post("/outlook", response_model=HazardOutlook)
def hazard_outlook(request: HazardRequest):
    """Screen up to seven days of hourly weather at one site. No data is fetched or persisted."""
    return outlook(request)


class ForecastInputs(BaseModel):
    """Optional fields are absent when that provider hour fails quality checks."""

    timestamp: str
    ivt_kg_m_s: Optional[float] = None
    mixing_height_m: Optional[float] = None
    precipitation_probability_pct: Optional[float] = None
    pm25_ug_m3: Optional[float] = None


class Enrichment(BaseModel):
    status: Literal["live", "partial", "unavailable"]
    source: str
    timeline: list[ForecastInputs]


@router.get("/weather", response_model=Enrichment, response_model_exclude_none=True)
def optional_hazard_weather(
    latitude: float = Query(..., ge=32, le=42.2),
    longitude: float = Query(..., ge=-125, le=-113.8),
):
    """Return optional forecast inputs. Match by timestamp, never by position."""
    return hazard_weather(latitude, longitude)


@router.get("/thunder")
def thunder(
    latitude: float = Query(..., ge=32, le=42.2),
    longitude: float = Query(..., ge=-125, le=-113.8),
):
    """NWS grid probabilities over their original valid periods. No hourly interpolation."""
    from ...data_ingestion.thunder import thunder_outlook
    return thunder_outlook(latitude, longitude)
