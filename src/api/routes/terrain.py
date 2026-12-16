"""North-up samples for the terrain viewer. Missing measurements stay missing."""

from threading import BoundedSemaphore
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Path
from pydantic import Field

from ...climate.basin import route
from ...climate.hazards import HazardRequest
from ...climate.models import GeographicPoint
from ...data_ingestion.front_inputs import surfaces, weather_fields
from ...data_ingestion.landscape import load_landscape
from ...fire_risk import front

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


_limit = BoundedSemaphore(2)


class BasinRequest(HazardRequest):
    area_km2: float = Field(gt=0, le=100000)
    storage_mm: float = Field(gt=0, le=5000)
    travel_h: float = Field(ge=0.1, le=720)
    initial_discharge_cms: float = Field(default=0.0, ge=0, le=1e6)


@router.post("/basin")
def basin(request: BasinRequest):
    try:
        return route(
            request,
            request.area_km2,
            request.storage_mm,
            request.travel_h,
            initial_discharge_cms=request.initial_discharge_cms,
        )
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex


class FrontRequest(HazardRequest):
    latitude: float = Field(ge=32, le=42.2)
    longitude: float = Field(ge=-125, le=-113.8)
    cell: Literal[40, 120] = 120
    year: Literal[2016, 2025] = 2025
    spatial: bool = False
    mapped_inputs: bool = False
    spotting: bool = False
    wind_following: bool = False
    elliptical: bool = False
    growth_threshold_ha_h: float | None = Field(None, gt=0, le=1e6)
    feedback: bool = False
    members: Literal[1, 5] = 1
    dead_pct: float = Field(default=6, ge=1, le=100)
    live_pct: float = Field(default=80, ge=10, le=400)


@router.post("/front")
def experiment(req: FrontRequest):
    """Fixed tile, explicitly experimental, never used for notifications."""
    if req.wind_following and not req.spotting:
        raise HTTPException(422, "Wind-following transport requires spotting")
    if len(req.timeline) > 12 or any(
        None in (h.temperature_c, h.humidity_pct, h.wind_speed_ms, h.wind_direction_deg, h.precipitation_mm_hr)
        for h in req.timeline
    ):
        raise HTTPException(422, "Supply one to twelve complete weather hours")
    if not _limit.acquire(False):
        raise HTTPException(503, "Scenario workers busy")
    try:
        lat, lon = req.latitude, req.longitude
        grid = load_landscape(lat, lon, req.cell, 32, year=req.year)
        weather, source = weather_fields(req.timeline, lat, lon, 65, req.cell, req.spatial)
        layers, ages = surfaces(lat, lon, 65, req.cell, req.timeline[0].timestamp) if req.mapped_inputs else ({}, {})
        options = dict(dead=req.dead_pct, live=req.live_pct)
        options.update(layers)
        runs = []
        outside = np.zeros(len(weather), dtype=int)
        increments = []
        for i in range(req.members):
            arr, rows = front.spread(
                GeographicPoint(lat, lon),
                grid,
                req.cell,
                weather,
                **options,
                spotting=req.spotting,
                wind_following=req.wind_following,
                elliptical=req.elliptical,
                feedback=req.feedback,
                seed=42 + i,
            )
            if not runs:
                history = rows
            outside += [r["off_grid_landings"] for r in rows]
            runs.append(arr)
            increments.append([r["growth_ha_h"] for r in rows])
        counts = []
        arrivals = np.stack(runs)
        for hour, row in enumerate(history, 1):
            reached = arrivals <= 3600 * hour
            extent = reached.sum(axis=(1, 2))
            count = reached.sum(axis=0)
            counts.append(count.ravel().tolist())
            growth = np.asarray(increments)[:, hour - 1]
            row.update(
                median_growth_ha_h=float(np.median(growth)),
                threshold_members=None
                if req.growth_threshold_ha_h is None
                else int((growth >= req.growth_threshold_ha_h).sum()),
                min_cells=int(extent.min()),
                median_cells=float(np.median(extent)),
                max_cells=int(extent.max()),
                edge_members=int(
                    (reached[:, [0, -1], :].any(axis=(1, 2)) | reached[:, :, [0, -1]].any(axis=(1, 2))).sum()
                ),
                ensemble_off_grid_landings=int(outside[hour - 1]),
            )
        return dict(
            engine="rust"
            if (front.ellipse.advance_ellipse if req.elliptical else front.advance_front) is not None
            else "python",
            advection_engine=("rust" if front.embers.trace_embers is not None else "python")
            if req.wind_following
            else None,
            growth_threshold_ha_h=req.growth_threshold_ha_h,
            surface="ellipse" if req.elliptical else "drift",
            ember_path=("advected" if req.wind_following else "straight") if req.spotting else "off",
            source=source,
            members=req.members,
            cell=req.cell,
            dimension=65,
            history=history,
            layer_age_hours=ages,
            counts=counts,
            off_grid_landings=int(outside[-1]),
            clipped=bool(outside[-1] or history[-1]["edge_members"]),
            missing_fuel=int((grid.vegetation == None).sum()),  # noqa: E711
            limitation="First member history. Counts are scenario frequencies. Unvalidated for safety decisions.",
        )
    except (KeyError, OSError, ValueError, TypeError, IndexError) as e:
        raise HTTPException(422, "Check mapped fuel at ignition, terrain coverage and optional inputs") from e
    finally:
        _limit.release()
