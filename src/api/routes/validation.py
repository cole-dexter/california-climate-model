"""Keep prospective records separate from the historical archive."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError

from ...climate.hazard_validation import hazard_validation
from ...db.database import get_session
from ...fire_risk.prospective import scorecard, station_skill
from ...fire_risk.report_timing import report_timing_study
from ...fire_risk.resolution_study import EVENTS, resolution_replay, resolution_study

router = APIRouter(prefix="/validation")


@router.get("/calibration")
def calibration():
    """Compare the original, adaptive and seasonal discovery probabilities."""
    from ...fire_risk.calibration import calibration_report
    try:
        return calibration_report()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Calibration archive unavailable") from exc


@router.get("/perimeters")
def perimeters():
    from ...fire_risk.perimeter_validation import perimeter_report
    try:
        return perimeter_report()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Perimeter study unavailable") from exc


@router.get("/perimeters/{event_id}")
def perimeter_layers(event_id: str):
    from ...fire_risk.perimeter_validation import perimeter_geojson
    if event_id not in {e["event_id"] for e in perimeters().get("events", [])}:
        raise HTTPException(404, "No progression study for this incident")
    return perimeter_geojson(event_id)


@router.get("/report-timing")
def report_timing():
    """Match forecast and station runs at actual CAL FIRE publication offsets."""
    try:
        return report_timing_study()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "The report timing study is unavailable.") from exc


@router.get("/hazards")
def hazards():
    """Archived HRRR thresholds and station observations at matching hours."""
    return hazard_validation()


@router.get("/resolution")
def resolution():
    """Compare 120 m and 40 m cells over the same extent."""
    return resolution_study()


@router.get("/resolution/{event_id}")
def footprints(event_id: str, terrain: Literal["mapped", "analytical"] = "mapped", cell_size_m: int = Query(40)):
    """Cumulative hourly GeoJSON for a fixed resolution experiment."""
    if event_id not in EVENTS:
        raise HTTPException(404, "Unknown resolution experiment")
    if cell_size_m not in (40, 120):
        raise HTTPException(422, "Choose 40 or 120 metre cells")
    return resolution_replay(event_id, terrain, cell_size_m)


@router.get("/station-skill")
def skill():
    """Historical forecast losses by station on the same eligible days as the occurrence archive."""
    try:
        return station_skill()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(503, "Station evaluation unavailable") from exc


@router.get("/prospective")
def prospective():
    """Only forecasts issued before the target Pacific day, with pending outcomes separated."""
    try:
        with get_session() as session:
            return scorecard(session)
    except SQLAlchemyError as exc:
        raise HTTPException(503, "The forecast database is unavailable.") from exc


@router.get("/candidate-checks")
def promotion():
    """Paired research checks and evidence required before changing defaults."""
    from ...climate.validation_policy import research_results
    return research_results()["candidate_checks"]
