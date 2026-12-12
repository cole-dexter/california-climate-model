"""
Live free U.S. government data feed & homelab alerting API endpoints.

All endpoints use zero-key public government APIs (NOAA/NWS, NIFC WFIGS, USGS 3DEP)
with graceful fallback when offline or rate-limited.
"""

from datetime import datetime, timezone
from typing import Dict, Any, Optional
from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field

from ...climate.weather_engine import WeatherSimulationEngine
from ...data_ingestion.live_feeds import (
    PACIFIC,
    fetch_nws_station_observation,
    fetch_nws_california_alerts,
    fetch_nifc_active_california_wildfires,
    fetch_usgs_elevation,
)
from ...db.database import (
    init_db,
    get_session,
    save_station_observation,
    update_daily_fwi_state,
    record_alert_event,
    get_recent_alerts,
)
from ...utils.alerts import dispatch_homelab_alert

router = APIRouter()
_weather_engine = WeatherSimulationEngine()


class TestAlertRequest(BaseModel):
    """Request model to test configured homelab webhook alerts."""

    title: str = Field(default="California Climate Model — Test Alert")
    message: str = Field(default="Test notification from your homelab California Climate Model.")
    severity: str = Field(default="high")


@router.get("/observations")
def get_live_station_observations(
    station_id: Optional[str] = Query(default=None, description="Optional single station ID (e.g. KLAX)"),
    persist: bool = Query(default=False, description="Persist observations & update stateful daily FWI in DB"),
) -> Dict[str, Any]:
    """
    Only recent, complete NOAA/NWS observations can update daily FWI.
    Stations with unavailable data are listed separately.
    """
    stations = _weather_engine.load_weather_stations()
    if station_id:
        stations = [s for s in stations if s["station_id"].upper() == station_id.upper()]

    results = []
    unavailable = []
    complete = 0

    if persist:
        init_db()

    for st in stations:
        sid = st["station_id"]
        obs = fetch_nws_station_observation(sid)
        if obs is None:
            unavailable.append(sid)
            continue
        cond = obs["conditions"]
        source = "noaa_nws_live"
        desc = obs.get("text_description", "")
        observed = datetime.fromisoformat(obs["observed_at"])

        valid = obs["status"] == "live"
        complete += int(valid)
        fwi_val = None
        if persist and valid:
            with get_session() as session:
                save_station_observation(
                    session, sid, st["latitude"], st["longitude"], st.get("elevation", 0.0),
                    cond, observed_at=observed.astimezone(timezone.utc).replace(tzinfo=None),
                    source=source, description=desc,
                )
                fwi_row = update_daily_fwi_state(session, sid, cond, obs_date=observed.astimezone(PACIFIC).date())
                fwi_val = fwi_row.fwi

        results.append({
            "station_id": sid,
            "name": st["name"],
            "climate_zone": st.get("climate_zone"),
            "latitude": st["latitude"],
            "longitude": st["longitude"],
            "elevation_m": st.get("elevation", 0.0),
            "source": source,
            "status": obs["status"],
            "observed_at": observed.isoformat(),
            "description": desc,
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "pressure_hpa": cond.pressure,
            "wind_speed_ms": cond.wind_speed,
            "wind_direction_deg": cond.wind_direction,
            "precipitation_mm_hr": obs["precipitation_mm_hr"],
            "vpd_kpa": round(cond.vpd_kpa, 3),
            "persisted_fwi": fwi_val,
        })

    return {
        "status": "unavailable" if not results else "partial" if complete != len(stations) else "live",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "total_stations": len(stations),
        "live_count": complete,
        "partial_count": len(results) - complete,
        "unavailable_stations": unavailable,
        "fallback_count": 0,
        "persisted": persist and bool(complete),
        "observations": results,
    }


@router.get("/alerts")
def get_live_nws_alerts(
    latitude: Optional[float] = Query(default=None, ge=-90, le=90),
    longitude: Optional[float] = Query(default=None, ge=-180, le=180),
) -> Dict[str, Any]:
    """Fetch active NWS alerts for a specific point or statewide when no point is provided."""
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="Specify latitude and longitude together")
    return fetch_nws_california_alerts(latitude=latitude, longitude=longitude)


@router.get("/wildfires")
def get_live_nifc_wildfires() -> Dict[str, Any]:
    """Fetch current active California wildfires from the public NIFC WFIGS feed."""
    return fetch_nifc_active_california_wildfires()


@router.get("/elevation/{latitude}/{longitude}")
def get_live_usgs_elevation(
    latitude: float = Path(..., ge=-90, le=90),
    longitude: float = Path(..., ge=-180, le=180),
) -> Dict[str, Any]:
    """Query USGS 3DEP live elevation for a coordinate (falls back to analytical California DEM)."""
    return fetch_usgs_elevation(latitude, longitude)


@router.get("/point-weather/{latitude}/{longitude}")
def get_live_point_weather(
    latitude: float = Path(..., ge=-90, le=90),
    longitude: float = Path(..., ge=-180, le=180),
) -> Dict[str, Any]:
    """Fetch free zero-key real-time Open-Meteo hourly weather and 7-day fire-weather outlook."""
    from ...data_ingestion.live_feeds import fetch_open_meteo_point_weather

    return fetch_open_meteo_point_weather(latitude, longitude)


@router.get("/air-quality/{latitude}/{longitude}")
def get_live_air_quality(
    latitude: float = Path(..., ge=-90, le=90),
    longitude: float = Path(..., ge=-180, le=180),
) -> Dict[str, Any]:
    """Fetch free zero-key real-time PM2.5, PM10, US AQI, and smoke aerosols from Open-Meteo."""
    from ...data_ingestion.live_feeds import fetch_open_meteo_air_quality

    return fetch_open_meteo_air_quality(latitude, longitude)


@router.get("/calfire-incidents")
def get_live_calfire_incidents() -> Dict[str, Any]:
    """Fetch live active California wildfire incidents from the public CAL FIRE GeoJSON feed."""
    from ...data_ingestion.live_feeds import fetch_calfire_active_incidents

    return fetch_calfire_active_incidents()


@router.post("/alerts/test")
def send_test_homelab_alert(request: TestAlertRequest) -> Dict[str, Any]:
    """Send a test notification to configured homelab webhooks (ntfy / Discord / Home Assistant)."""
    init_db()
    results = dispatch_homelab_alert(
        title=request.title,
        message=request.message,
        severity=request.severity,
        metadata={"source": "manual_test"},
    )
    delivered = any(r.get("delivered") for r in results)
    channel = ",".join(r["channel"] for r in results) if results else "none_configured"

    with get_session() as session:
        record_alert_event(
            session,
            station_id="SYSTEM",
            alert_type="test",
            severity=request.severity,
            message=request.message,
            delivered=delivered,
            channel=channel,
        )

    return {
        "status": "sent" if delivered else "recorded_no_webhooks_configured",
        "channels": results,
        "timestamp": datetime.utcnow().isoformat(),
    }


@router.get("/alerts/history")
def get_alert_history(
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    """Get persisted homelab fire danger & Red Flag alert history."""
    init_db()
    with get_session() as session:
        alerts = get_recent_alerts(session, limit=limit)
    return {"total": len(alerts), "alerts": alerts}


@router.get("/alerts/channels")
def get_alert_channels() -> Dict[str, Any]:
    """List all supported notification channels (Home Assistant, ntfy, Discord, Slack, Apprise, Webhook) and configuration status."""
    from ...utils.alerts import get_configured_alert_channels

    channels = get_configured_alert_channels()
    return {
        "configured_count": sum(1 for c in channels if c["configured"]),
        "channels": channels,
        "homekit_bridge": "integrations/homebridge-california-climate",
    }
