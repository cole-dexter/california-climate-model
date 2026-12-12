"""Offline sensitivity of four matched spread runs per California wildfire replay."""

from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile
from zlib import error as CompressionError

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_bounds

from ..climate.models import AtmosphericConditions, GeographicPoint
from ..climate.replays import run_historical_replay
from ..data_ingestion.landscape import LandscapeGrid, _bbox, _bounds, _classify_fuels
from ..utils.config import config
from .grid_spread import simulate_2d_terrain_fire_spread

EVENTS = ("camp_fire_2018", "woolsey_fire_2018", "august_complex_2020")
WIDTH_M = 7800
COMPARISON_HOUR = 2
MOISTURE_PCT = 5.5
ARCHIVES = {120: "landscape_samples.npz", 40: "resolution_study.npz"}
MANIFEST = "resolution_study.json"


def _read_tiles(directory: Path) -> dict[str, np.ndarray]:
    """Check each archived array independently. Never query a live service or use local overrides."""
    try:
        manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
        digests = manifest["array_sha256"]
        if not isinstance(digests, dict):
            return {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    bands = {}
    for cell, filename in ARCHIVES.items():
        dimension = WIDTH_M // cell
        try:
            with np.load(directory / filename, allow_pickle=False) as archive:
                for key in archive.files:
                    if key not in digests:
                        continue
                    band = archive[key]
                    dtype = "<f4" if key.startswith("DEM_") else "<i2"
                    if (
                        band.dtype == dtype
                        and band.shape == (dimension, dimension)
                        and sha256(band.tobytes()).hexdigest() == digests[key]
                    ):
                        bands[key] = band
        except (OSError, ValueError, TypeError, BadZipFile, CompressionError, EOFError):
            continue
    return bands


def _tile(bands: dict, bounds: tuple, n: int) -> LandscapeGrid:
    key = f"2016_{n}_{_bbox(bounds)}"
    dem = bands.get(f"DEM_{key}")
    codes = bands.get(f"FBFM40_{key}")
    if dem is None:
        dem = np.full((n, n), np.nan)
    if codes is None:
        codes = np.zeros((n, n), dtype=np.int16)
    fuels = _classify_fuels(codes)
    heights = int(np.count_nonzero((dem >= -150) & (dem <= 5000)))
    known = int(np.count_nonzero(fuels))
    count = n * n
    return LandscapeGrid(
        dem,
        fuels,
        {
            "status": "available" if heights == known == count else "unavailable",
            "elevation_coverage_pct": round(100 * heights / count, 3),
            "fuel_coverage_pct": round(100 * known / count, 3),
            "nonburnable_pct": round(100 * int(np.count_nonzero(fuels == "nonburnable")) / count, 3)
            if known == count
            else None,
        },
    )


def _run(options: dict, cell: int, tile: LandscapeGrid | None) -> tuple[dict, list]:
    n = WIDTH_M // cell
    row = {
        "terrain": "mapped" if tile else "analytical",
        "cell_size_m": cell,
        "grid_dimension": n,
        "status": "available",
        "ignition_burnable": None,
        "elevation_coverage_pct": None,
        "fuel_coverage_pct": None,
        "nonburnable_pct": None,
        "comparison_acres": None,
        "comparison_cells": None,
        "burned_area_acres": None,
        "boundary_reached": None,
        "first_boundary_hour": None,
        "hourly_acres": [],
    }
    if tile:
        row.update(tile.metadata)
        if tile.metadata["status"] != "available":
            return row, []  # A partially synthetic run would invalidate the paired comparison.
    output = simulate_2d_terrain_fire_spread(
        **options,
        cell_size_m=cell,
        grid_radius_cells=n // 2,
        landscape=tile,
        auto_expand=False,
    )
    status = output["grid_status"]
    burnable = bool(status["ignitions_used"])
    snapshot = output["isochrones"][COMPARISON_HOUR - 1]
    row.update(
        status="available" if burnable else "nonburnable",
        ignition_burnable=burnable,
        comparison_acres=snapshot["burned_acres"],
        comparison_cells=snapshot["geojson"]["properties"]["cell_count"],
        burned_area_acres=output["burned_area_acres"],
        boundary_reached=status["boundary_reached"],
        first_boundary_hour=status["first_boundary_hour"],
        hourly_acres=[frame["burned_acres"] for frame in output["isochrones"]],
    )
    return row, output["isochrones"]


def _comparison_geometry(frames: list) -> dict | None:
    """Exclude missing and clipped snapshots. Nonburnable ignitions have null geometry."""
    if not frames or frames[COMPARISON_HOUR - 1]["boundary_reached"]:
        return None
    return frames[COMPARISON_HOUR - 1]["geojson"]["geometry"]


def _contrast(terrain: str, bounds: tuple, shapes: list) -> dict:
    """Compare a pair on a common fine lattice. Each 120 m square covers exactly nine 40 m squares."""
    result = {"terrain": terrain, "change_pct": None, "overlap_pct": None}
    if any(shape is None for shape in shapes):
        return result
    n = WIDTH_M // min(ARCHIVES)
    transform = from_bounds(*bounds, n, n)
    coarse, fine = [rasterize([shape], out_shape=(n, n), transform=transform).astype(bool) for shape in shapes]
    result["change_pct"] = round(100 * (int(fine.sum()) / int(coarse.sum()) - 1), 2)
    result["overlap_pct"] = round(100 * int((coarse & fine).sum()) / int((coarse | fine).sum()), 2)
    return result


def _scenario(replay: dict) -> tuple[dict, tuple]:
    location = replay["location"]
    point = GeographicPoint(location["latitude"], location["longitude"])
    bounds = _bounds(point.latitude, point.longitude, min(ARCHIVES), WIDTH_M // min(ARCHIVES))
    schedule = [
        {
            "hour": step["hour"],
            "temperature": step["temperature_c"],
            "humidity": step["humidity_pct"],
            "wind_speed": step["wind_speed_ms"],
            "wind_direction": step["wind_direction_deg"],
            "precipitation": step["precipitation_mm_hr"],
        }
        for step in replay["timeline"]
    ]
    weather = {key: value for key, value in schedule[0].items() if key != "hour"}
    options = {
        "ignition_point": point,
        "conditions": AtmosphericConditions(**weather, pressure=1013.25, cloud_cover=10, visibility=18, uv_index=7),
        "time_hours": len(schedule) - 1,
        "wind_schedule": schedule,
        "fuel_moisture_pct": MOISTURE_PCT,
        "enable_spotting": True,
    }
    return options, bounds


def resolution_replay(event_id: str, terrain: str = "mapped", cell_size_m: int = 40) -> dict:
    """Return cumulative hourly GeoJSON for one study run, including clipping flags."""
    if event_id not in EVENTS or terrain not in ("mapped", "analytical") or cell_size_m not in ARCHIVES:
        raise ValueError("Unsupported resolution study run")
    replay = run_historical_replay(event_id)
    options, bounds = _scenario(replay)
    tile = _tile(_read_tiles(config.data_dir), bounds, WIDTH_M // cell_size_m) if terrain == "mapped" else None
    row, frames = _run(options, cell_size_m, tile)
    features = []
    for frame in frames:
        feature = frame["geojson"]
        feature["properties"].update(
            event_id=event_id,
            terrain=terrain,
            cell_size_m=cell_size_m,
            timestamp=replay["timeline"][int(frame["hour"])]["timestamp"],
            burned_acres=frame["burned_acres"],
            boundary_reached=frame["boundary_reached"],
            status=row["status"],
            modeled=True,
        )
        features.append(feature)
    return {"type": "FeatureCollection", "status": row["status"], "features": features}


def _event(event_id: str, bands: dict) -> dict:
    replay = run_historical_replay(event_id)
    options, bounds = _scenario(replay)
    point = options["ignition_point"]
    runs, comparisons = [], []
    for terrain in ("analytical", "mapped"):
        shapes = []
        for cell in ARCHIVES:
            tile = _tile(bands, bounds, WIDTH_M // cell) if terrain == "mapped" else None
            row, frames = _run(options, cell, tile)
            runs.append(row)
            shapes.append(_comparison_geometry(frames))
        comparisons.append(_contrast(terrain, bounds, shapes))
    return {
        "event_id": event_id,
        "name": replay["name"],
        "start": replay["timeline"][0]["timestamp"],
        "latitude": point.latitude,
        "longitude": point.longitude,
        "duration_hours": options["time_hours"],
        "runs": runs,
        "comparisons": comparisons,
    }


@lru_cache(maxsize=1)
def _study(directory: Path, revisions: tuple) -> dict:
    bands = _read_tiles(directory)
    events = [_event(key, bands) for key in EVENTS]
    complete = all(run["status"] != "unavailable" for event in events for run in event["runs"])
    return {
        "status": "available" if complete else "partial",
        "domain_width_m": WIDTH_M,
        "comparison_hour": COMPARISON_HOUR,
        "fuel_moisture_pct": MOISTURE_PCT,
        "enable_spotting": True,
        "auto_expand": False,
        "source": "Bundled replay weather, USGS 3DEP elevation and LANDFIRE 2016 FBFM40 fuels",
        "limitations": [
            "Modeled sensitivity only. Later final perimeters cannot establish hourly forecast accuracy.",
            "Fixed grid edges can truncate spread from the first reported boundary hour.",
            "Grid spacing changes terrain sampling, fuel barriers, ignition area and spotting behavior.",
            "A nonburnable ignition produces zero modeled surface spread. Missing mapped data have no estimate.",
            "The August Complex replay represents one hypothetical start within a multi-fire event.",
        ],
        "events": events,
    }


def resolution_study() -> dict:
    """Run all fixed scenarios offline. Recompute if any archived input changes."""
    directory = config.data_dir
    revisions = []
    for name in [*ARCHIVES.values(), MANIFEST]:
        try:
            revisions.append((directory / name).stat().st_mtime_ns)
        except OSError:
            revisions.append(None)
    return deepcopy(_study(directory, tuple(revisions)))
