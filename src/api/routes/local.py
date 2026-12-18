"""Local outlooks use request bodies to avoid storing locations in access log URLs."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Optional
from rasterio.warp import transform

from ...fire_risk.local_outlook import outlook
from ...fire_risk.local_exposure import scenario
from ...fire_risk.local_discovery import tile_corner
from ...fire_risk.local_outlook import model
from ...utils.address_monitor import evaluate_monitored_address
from ...data_ingestion import local_signals

router = APIRouter()


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    latitude: float = Field(ge=32, le=42.5)
    longitude: float = Field(ge=-125, le=-113.5)


class OutlookRequest(Point):
    fetch: bool = True


class SignalRequest(Point):
    radius_km: float = Field(default=40, ge=1, le=150)


class ScenarioRequest(Point):
    origin_latitude: Optional[float] = Field(None, ge=32, le=42.5)
    origin_longitude: Optional[float] = Field(None, ge=-125, le=-113.5)
    row: Optional[int] = Field(None, ge=0, lt=20)
    column: Optional[int] = Field(None, ge=0, lt=20)

    @model_validator(mode="after")
    def origin(self):
        present = tuple(x is not None for x in (self.origin_latitude, self.origin_longitude, self.row, self.column))
        if present not in ((True, True, False, False), (False, False, True, True)):
            raise ValueError("Select either an origin coordinate pair or a map cell")
        return self


@router.post("/conditions")
def local_conditions(point: Point, response: Response):
    """Explicit point check. Shares coordinates with weather providers. Never saves or dispatches."""
    response.headers["Cache-Control"] = "private, no-store"
    monitor = dict(
        id=None,
        label="Selected location",
        address="",
        wildfire_radius_miles=25,
        aqi_threshold=100,
        **point.model_dump(),
    )
    data = evaluate_monitored_address(monitor, wildfires=[], send_notifications=False)
    summary = {k: data[k] for k in ("feeds", "evaluated_at", "current_weather", "air_quality", "coverage_complete")}
    for key in ("nws_current", "nws_upcoming"):
        summary[key] = [
            {k: r.get(k) for k in ("event", "url", "issuer", "onset", "expires", "headline")} for r in data[key]
        ]
    return summary


@router.post("/scenario")
def exposure_scenario(point: ScenarioRequest, response: Response):
    """Hypothetical six-hour neighborhood exposure under twelve perturbations."""
    response.headers["Cache-Control"] = "private, no-store"
    lat, lon = point.origin_latitude, point.origin_longitude
    if point.row is not None:
        m = model()
        loc = m.locate(point.latitude, point.longitude)
        if not loc:
            raise HTTPException(422, "Location outside mapped coverage")
        x, y = tile_corner(m.grid["tiles"][loc[0]])
        xs, ys = transform("EPSG:3310", "EPSG:4326", [x + (point.column + 0.5) * 1000], [y + (19.5 - point.row) * 1000])
        lat, lon = ys[0], xs[0]
    return scenario(point.latitude, point.longitude, lat, lon)


@router.post("/signals")
def local_observations(point: SignalRequest, response: Response):
    """Current thermal evidence and nearby report points. No alert delivery."""
    response.headers["Cache-Control"] = "private, no-store"
    return local_signals.nearby(**point.model_dump())


@router.post("/outlook")
def local_outlook(point: OutlookRequest, response: Response):
    """Conditional spatial rank and an experimental, non-alerting 24 h discovery outlook."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return outlook(**point.model_dump())
    except (ValueError, OSError, KeyError) as exc:
        raise HTTPException(503, "Local model is unavailable") from exc
