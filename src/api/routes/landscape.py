"""Observed final fire perimeters and gridded inputs for terrain-aware simulations."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Literal

from fastapi import APIRouter, Path as PathParam, Query

from ...data_ingestion.landscape import load_landscape
from ...utils.config import config

router = APIRouter()


@lru_cache(maxsize=1)
def _perimeters(directory: Path) -> Dict[str, Any]:
    data = json.loads((directory / "fire_perimeters.json").read_text(encoding="utf-8"))
    return {feature["properties"]["event_id"]: feature for feature in data["features"]}


@router.get("/perimeter/{event_id}")
def observed_perimeter(event_id: str) -> Dict[str, Any]:
    """Final CAL FIRE boundary and containment date, independent of the modeled replay clock."""
    try:
        feature = _perimeters(config.data_dir).get(event_id)
    except (OSError, ValueError):
        feature = None
    properties = feature["properties"] if feature else {}
    return {
        "status": "available" if feature else "unavailable",
        "source": "CAL FIRE / FRAP",
        "source_url": "https://data.ca.gov/dataset/california-historical-fire-perimeters",
        "event_id": event_id,
        "stage": "final",
        "date": properties.get("containment_date"),
        "geojson": {"type": "FeatureCollection", "features": [feature] if feature else []},
    }


@router.get("/summary/{latitude}/{longitude}")
def grid_summary(
    latitude: float = PathParam(..., ge=32, le=42.2),
    longitude: float = PathParam(..., ge=-125, le=-113.8),
    cell_size_m: float = Query(120.0, ge=30, le=1000),
    grid_radius_cells: int = Query(32, ge=8, le=100),
    year: Literal["2016", "2025"] = "2025",
) -> Dict[str, Any]:
    """Check elevation and fuel coverage for a spread grid without running a simulation."""
    return load_landscape(latitude, longitude, cell_size_m, grid_radius_cells, year=int(year)).metadata
