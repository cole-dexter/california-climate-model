"""North-up samples for the terrain viewer. Missing measurements stay missing."""

from typing import Literal

import numpy as np
from fastapi import APIRouter, Path

from ...data_ingestion.landscape import load_landscape

router = APIRouter()


@router.get("/{latitude}/{longitude}")
def terrain(
    latitude: float = Path(..., ge=32, le=42.2),
    longitude: float = Path(..., ge=-125, le=-113.8),
    year: Literal["2016", "2025"] = "2025",
) -> dict:
    """Get the same 65 × 65 mapped input grid as the default 2D spread run.

    Both arrays are row-major, starting at the northwest cell center. Fuel IDs
    index fuel_classes. JSON null means the data source has no value there.
    """
    cell, radius = 120, 32
    grid = load_landscape(latitude, longitude, cell, radius, year=int(year))
    heights = grid.elevation_m.ravel()
    vegetation = grid.vegetation.ravel()
    classes = sorted({v for v in vegetation if v is not None})
    ids = {name: index for index, name in enumerate(classes)}
    return {
        "latitude": latitude,
        "longitude": longitude,
        "year": int(year),
        "dimension": 2 * radius + 1,
        "cell_size_m": cell,
        "elevation_m": np.where(np.isfinite(heights), np.round(heights, 1), None).tolist(),
        "fuel_classes": classes,
        "fuel": [ids.get(v) for v in vegetation],
        **grid.metadata,
    }
