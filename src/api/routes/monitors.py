"""
REST API routes for user-monitored California addresses, incident-specific
default alert radii, preference updates, and on-demand threat sweeps.
"""

from typing import Any, Dict, Literal, Optional
from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field

from ...db.database import (
    create_monitored_address,
    delete_monitored_address,
    get_monitored_address,
    get_session,
    init_db,
    list_monitored_addresses,
    record_alert_event,
    update_monitored_address,
)
from ...utils.address_monitor import (
    INCIDENT_DEFAULT_RADII_MILES,
    evaluate_monitored_address,
    geocode_california_address,
)

router = APIRouter()
LEGACY_RADIUS = "Legacy setting retained for compatibility. Point alerts do not use a radius."
RiskTier = Literal["low", "moderate", "high", "very_high", "extreme"]


class CreateMonitorRequest(BaseModel):
    """Create a monitored address with a wildfire radius and point-based alert thresholds."""

    label: str = Field(..., min_length=1, max_length=80, description="Friendly name (e.g. Home, Tahoe Cabin)")
    address: str = Field(..., min_length=2, max_length=256, description="Street address, city, or ZIP in California")
    latitude: Optional[float] = Field(default=None, ge=32.0, le=42.5)
    longitude: Optional[float] = Field(default=None, ge=-125.0, le=-113.5)
    wildfire_radius_miles: float = Field(default=25.0, ge=1.0, le=200.0)
    red_flag_radius_miles: float = Field(description=LEGACY_RADIUS, default=35.0, ge=5.0, le=200.0)
    smoke_radius_miles: float = Field(description=LEGACY_RADIUS, default=50.0, ge=5.0, le=250.0)
    heat_flood_radius_miles: float = Field(description=LEGACY_RADIUS, default=30.0, ge=5.0, le=200.0)
    aqi_threshold: float = Field(default=100.0, ge=25.0, le=350.0)
    min_fire_risk: RiskTier = Field(default="very_high")
    enabled: bool = Field(default=True)


class UpdateMonitorRequest(BaseModel):
    """Update alert radii, thresholds, or enabled state for a monitored address."""

    label: Optional[str] = Field(default=None, min_length=1, max_length=80)
    wildfire_radius_miles: Optional[float] = Field(default=None, ge=1.0, le=200.0)
    red_flag_radius_miles: Optional[float] = Field(description=LEGACY_RADIUS, default=None, ge=5.0, le=200.0)
    smoke_radius_miles: Optional[float] = Field(description=LEGACY_RADIUS, default=None, ge=5.0, le=250.0)
    heat_flood_radius_miles: Optional[float] = Field(description=LEGACY_RADIUS, default=None, ge=5.0, le=200.0)
    aqi_threshold: Optional[float] = Field(default=None, ge=25.0, le=350.0)
    min_fire_risk: Optional[RiskTier] = Field(default=None)
    enabled: Optional[bool] = Field(default=None)


@router.get("/defaults")
def get_incident_default_radii() -> Dict[str, Any]:
    """Return recommended default alert ranges per incident type and their rationale."""
    return {
        "defaults": INCIDENT_DEFAULT_RADII_MILES,
        "units": "miles",
    }


@router.get("")
def list_monitors() -> Dict[str, Any]:
    """List all user-configured monitored addresses and their alert range preferences."""
    init_db()
    with get_session() as session:
        monitors = list_monitored_addresses(session)
    return {"total": len(monitors), "monitors": monitors}


@router.post("")
def add_monitor(request: CreateMonitorRequest) -> Dict[str, Any]:
    """
    Add a new monitored California address. Automatically geocodes the address
    using zero-key OpenStreetMap Nominatim if latitude/longitude are omitted.
    """
    init_db()
    lat, lon = request.latitude, request.longitude
    resolved_address = request.address.strip()
    geocode_source = "manual_coordinates"

    if lat is None or lon is None:
        try:
            geo = geocode_california_address(resolved_address)
            lat = geo["latitude"]
            lon = geo["longitude"]
            resolved_address = geo["display_name"]
            geocode_source = geo["source"]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    with get_session() as session:
        created = create_monitored_address(
            session,
            label=request.label.strip(),
            address=resolved_address,
            latitude=lat,
            longitude=lon,
            wildfire_radius_miles=request.wildfire_radius_miles,
            red_flag_radius_miles=request.red_flag_radius_miles,
            smoke_radius_miles=request.smoke_radius_miles,
            heat_flood_radius_miles=request.heat_flood_radius_miles,
            aqi_threshold=request.aqi_threshold,
            min_fire_risk=request.min_fire_risk,
            enabled=request.enabled,
        )

    return {"monitor": created, "geocode_source": geocode_source}


@router.patch("/{monitor_id}")
def patch_monitor(
    request: UpdateMonitorRequest,
    monitor_id: int = Path(..., ge=1),
) -> Dict[str, Any]:
    """Update alert ranges, AQI threshold, risk tier, or enabled toggle for a monitored address."""
    init_db()
    with get_session() as session:
        updated = update_monitored_address(
            session, monitor_id, request.model_dump(exclude_none=True)
        )
    if updated is None:
        raise HTTPException(status_code=404, detail="Monitored address not found")
    return {"monitor": updated}


@router.delete("/{monitor_id}")
def remove_monitor(monitor_id: int = Path(..., ge=1)) -> Dict[str, Any]:
    """Delete a monitored address."""
    init_db()
    with get_session() as session:
        deleted = delete_monitored_address(session, monitor_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Monitored address not found")
    return {"deleted": True, "id": monitor_id}


@router.post("/{monitor_id}/evaluate")
def evaluate_single_monitor(
    monitor_id: int = Path(..., ge=1),
    send_notifications: bool = Query(default=False, description="Dispatch webhooks if alerts trigger"),
) -> Dict[str, Any]:
    """Run an immediate proximity & fire-weather evaluation for a single monitored address."""
    init_db()
    with get_session() as session:
        mon = get_monitored_address(session, monitor_id)
    if mon is None:
        raise HTTPException(status_code=404, detail="Monitored address not found")

    result = evaluate_monitored_address(mon, send_notifications=send_notifications)

    if send_notifications and result["triggered_alerts"]:
        with get_session() as session:
            for al in result["triggered_alerts"]:
                record_alert_event(
                    session,
                    station_id=f"ADDR:{mon['label'][:24]}",
                    alert_type=al["type"],
                    severity=al["severity"],
                    message=al["message"],
                    fwi=result["current_weather"].get("fwi"),
                    delivered=any(d.get("delivered") for d in result["notifications_dispatched"]),
                    channel=",".join({d["channel"] for d in result["notifications_dispatched"]}) or "none",
                )

    return result


@router.post("/evaluate-all")
def evaluate_all_monitors(
    send_notifications: bool = Query(default=False, description="Dispatch webhooks for triggered alerts"),
) -> Dict[str, Any]:
    """Evaluate all enabled monitored addresses in one sweep (ideal for Celery Beat / Home Assistant cron)."""
    init_db()
    with get_session() as session:
        monitors = [m for m in list_monitored_addresses(session) if m["enabled"]]

    results = [
        evaluate_monitored_address(m, send_notifications=send_notifications)
        for m in monitors
    ]
    alerts_triggered = sum(r["triggered_count"] for r in results)
    return {
        "evaluated": len(results),
        "alerts_triggered": alerts_triggered,
        "results": results,
    }
