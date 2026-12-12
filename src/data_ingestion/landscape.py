"""Sample terrain and fuels on the same north-up grid as the spread solver."""

import json
import logging
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from zipfile import BadZipFile

import httpx
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject

from ..utils.config import config
from . import product_cache

try:
    from _ca_climate_core import classify_fuels as _native_classify
except ImportError:  # Optional extension or pre-2.8 wheel.
    _native_classify = None

_DEM = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer"
_LANDFIRE = "https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF{year}/LF{year}_{product}_CONUS/ImageServer"
_LOG = logging.getLogger(__name__)
_FETCH = ThreadPoolExecutor(max_workers=6, thread_name_prefix="landscape")
_Bounds = Tuple[float, float, float, float]

# Group Scott & Burgan codes into the model's representative fuel families.
# Unknowns are missing data, distinct from mapped non-burnable cells.
_FUEL_FAMILIES = {
    "nonburnable": (91, 92, 93, 98, 99),  # urban, snow, agricultural, water, bare
    "agricultural": (101,),  # GR1 short sparse grass
    "grassland": (*range(102, 110), 121, 122),
    "desert_shrub": (141,),
    "chaparral": (123, 124, *range(142, 150)),
    "oak_woodland": (161, 162, 163),
    "coniferous_forest": (164, 165, *range(181, 190), *range(201, 205)),
}


# One table for both paths. Local indices refer only to _FUEL_LABELS. Solver
# fuel IDs are assigned when packing the (possibly edited) public labels.
MISSING_FUEL = 255
_FUEL_LABELS = np.full(256, None, dtype=object)
_FUEL_LOOKUP = np.full(256, MISSING_FUEL, dtype=np.uint8)
for _i, (_family, _codes) in enumerate(_FUEL_FAMILIES.items()):
    _FUEL_LABELS[_i] = _family
    _FUEL_LOOKUP[list(_codes)] = _i
_FUEL_LOOKUP.setflags(write=False)


def _classify_fuels(codes: np.ndarray) -> np.ndarray:
    """Map exact integral FBFM40 codes without coalescing unknown and nonburnable cells."""
    if _native_classify is not None and codes.size <= 201**2:
        raw = np.asarray(codes, dtype=np.float64, order="C").tobytes()
        packed = _native_classify(raw, _FUEL_LOOKUP.tobytes())
        ids = np.frombuffer(packed, dtype=np.uint8).reshape(codes.shape)
    else:
        valid = (codes >= 0) & (codes < 256) & (codes == np.trunc(codes))
        ids = _FUEL_LOOKUP[np.where(valid, codes, 0).astype(np.uint8)]
    return _FUEL_LABELS[ids]


@dataclass
class LandscapeGrid:
    elevation_m: np.ndarray  # nan means unavailable
    vegetation: np.ndarray  # solver class or None
    metadata: Dict[str, Any]
    # A caller-supplied array has no implied coverage beyond its edges.
    resample: Optional[Callable[[int], "LandscapeGrid"]] = field(default=None, repr=False, compare=False)

    resample_at: Optional[Callable[[int, float], Optional["LandscapeGrid"]]] = field(default=None, repr=False, compare=False)

    def expanded(self, radius: int, cell_size_m: Optional[float] = None) -> Optional["LandscapeGrid"]:
        """Only extend mapped runs if both layers cover the entire new domain."""
        if cell_size_m is not None:
            if self.resample_at is None:
                return None
            expanded = self.resample_at(radius, cell_size_m)
        elif self.resample is not None:
            expanded = self.resample(radius)
        else:
            return None
        shape = (2 * radius + 1,) * 2
        if (
            expanded is None
            or expanded.elevation_m.shape != shape
            or expanded.vegetation.shape != shape
            or not np.isfinite(expanded.elevation_m).all()
            or np.count_nonzero(expanded.vegetation) != shape[0] ** 2
        ):
            return None
        return expanded


def _bounds(latitude: float, longitude: float, cell_size_m: float, n: int) -> _Bounds:
    # Outer edges are half a cell beyond the centers of the outermost cells.
    dy = n * cell_size_m / (2 * 111320.0)
    dx = dy / max(math.cos(math.radians(latitude)), 0.1)
    return longitude - dx, latitude - dy, longitude + dx, latitude + dy


def _bbox(bounds: _Bounds) -> str:
    return ",".join(f"{v:.9f}" for v in bounds)


@lru_cache(maxsize=1)
def _samples(directory: Path) -> Dict[str, np.ndarray]:
    """Small frozen extracts for the default site and wildfire replays, indexed by exact request."""
    extracts = {}
    for filename in ("landscape_samples.npz", "resolution_study.npz"):
        try:
            with np.load(directory / filename, allow_pickle=False) as samples:
                extracts.update(dict(samples))
        except (OSError, ValueError, BadZipFile):
            continue
    return extracts


def _export(url: str, bounds: _Bounds, n: int, continuous: bool) -> np.ndarray:
    # ArcGIS defaults to a rendered hillshade or colormap. Request raw values.
    params = {
        "f": "image",
        "bboxSR": 4326,
        "imageSR": 4326,
        "bbox": _bbox(bounds),
        "size": f"{n},{n}",
        "format": "tiff",
        "adjustAspectRatio": "false",
        "renderingRule": '{"rasterFunction":"None"}',
        "pixelType": "F32" if continuous else "S16",
        "interpolation": "RSP_BilinearInterpolation" if continuous else "RSP_NearestNeighbor",
    }
    response = httpx.get(f"{url}/exportImage", params=params, timeout=config.live_data_timeout_seconds)
    response.raise_for_status()
    with MemoryFile(response.content) as file, file.open(driver="GTiff") as src:
        if (
            src.shape != (n, n)
            or src.count != 1
            or src.crs != rasterio.CRS.from_epsg(4326)
            or not np.allclose(src.bounds, bounds, atol=1e-7, rtol=0)
            or src.dtypes[0] != ("float32" if continuous else "int16")
        ):
            raise ValueError("Image service returned a rendered, misaligned or invalid grid")
        return src.read(1, masked=True).astype(float).filled(np.nan)


def _read_file(path: str, bounds: _Bounds, n: int, continuous: bool) -> np.ndarray:
    # Stream only the relevant window, including when the local GeoTIFF is in Albers.
    result = np.full((n, n), np.nan)
    with rasterio.open(path, driver="GTiff") as src:
        if not src.crs or src.count != 1:
            raise ValueError("Expected a georeferenced single-band raster")
        reproject(
            source=rasterio.band(src, 1),
            destination=result,
            dst_crs="EPSG:4326",
            dst_transform=from_bounds(*bounds, n, n),
            dst_nodata=np.nan,
            resampling=Resampling.bilinear if continuous else Resampling.nearest,
        )
    return result


@lru_cache(maxsize=64)
def _band(url: str, path: Optional[str], revision: int, bounds: _Bounds, n: int, continuous: bool) -> np.ndarray:
    # Include the local modification time in the key. Exceptions are never cached.
    if path:
        values = _read_file(path, bounds, n, continuous)
    else:
        key = ("terrain", url, bounds, n, continuous, revision)
        cached = product_cache.read(key)
        if cached and len(cached) == n * n * 8:
            values = np.frombuffer(cached, dtype="<f8").reshape(n, n).copy()
        else:
            values = _export(url, bounds, n, continuous)
            if np.isfinite(values).any():
                product_cache.write(key, values.astype("<f8", copy=False).tobytes(), 86400)
    if continuous:
        # Some exports have undeclared sentinel values. Keep below-sea-level CA elevations.
        values[(values < -150) | (values > 5000)] = np.nan
    values.setflags(write=False)
    return values


def _load(product: str, year: int, bounds: _Bounds, n: int) -> Tuple[np.ndarray, Optional[str]]:
    is_dem = product == "DEM"
    url = _DEM if is_dem else _LANDFIRE.format(year=year, product=product)
    name = "USGS 3DEP" if is_dem else f"LANDFIRE {year} {product}"
    path = os.getenv(f"LANDSCAPE_{product}_PATH")
    offline = os.getenv("LANDSCAPE_OFFLINE", "").lower() in {"1", "true", "yes"}
    try:
        if path:
            path = path.replace("{year}", str(year))
            values = _band(url, path, Path(path).stat().st_mtime_ns, bounds, n, is_dem)
            return values, f"Local {product}"
        sample = _samples(config.data_dir).get(f"{product}_{year}_{n}_{_bbox(bounds)}")
        if sample is not None and sample.shape == (n, n):
            return sample.astype(float), f"{name} (archived)"
        if not offline:
            return _band(url, None, int(time.time() // 86400), bounds, n, is_dem), name
    except (httpx.HTTPError, OSError, rasterio.errors.RasterioError, ValueError) as error:
        _LOG.warning("No %s grid (%s)", product, type(error).__name__)
    return np.full((n, n), np.nan), None


@lru_cache(maxsize=1)
def _evt_names(directory: Path) -> Dict[str, str]:
    return json.loads((directory / "landfire_evt_2025.json").read_text(encoding="utf-8"))


def _dominant_type(values: np.ndarray) -> Optional[str]:
    """Name the modal LANDFIRE Existing Vegetation Type, separate from fuel behavior."""
    codes, counts = np.unique(values[values > 0], return_counts=True)
    if not len(codes):
        return None
    code = str(int(codes[counts.argmax()]))
    try:
        return _evt_names(config.data_dir).get(code, f"EVT {code}")
    except (OSError, ValueError):
        return f"EVT {code}"


def load_landscape(
    latitude: float, longitude: float, cell_size_m: float, grid_radius_cells: int, *, year: int = 2025
) -> LandscapeGrid:
    """Fetch one set of grids per ensemble. Never pass substitute data off as measured."""
    if year not in (2016, 2025):
        raise ValueError("Supported LANDFIRE vintages are 2016 and 2025")
    n = 2 * grid_radius_cells + 1
    bounds = _bounds(latitude, longitude, cell_size_m, n)
    dem = _FETCH.submit(_load, "DEM", year, bounds, n)
    fuel = _FETCH.submit(_load, "FBFM40", year, bounds, n)
    # The bundled EVT legend belongs only to LF2025. Never show modern vegetation in a replay.
    evt = _FETCH.submit(_load, "EVT", year, bounds, n) if year == 2025 else None
    elevation, dem_source = dem.result()
    codes, fuel_source = fuel.result()
    vegetation = _classify_fuels(codes)

    dominant, evt_source = None, None
    if evt:
        types, evt_source = evt.result()
        dominant = _dominant_type(types)
    elevation_count = np.isfinite(elevation).sum()
    fuel_count = int(np.count_nonzero(vegetation))
    center = elevation[grid_radius_cells, grid_radius_cells]
    ignition = vegetation[grid_radius_cells, grid_radius_cells]
    status = "partial"
    if elevation_count == fuel_count == n * n:
        status = "available"
    elif elevation_count == fuel_count == 0:
        status = "unavailable"
    return LandscapeGrid(
        elevation_m=elevation,
        vegetation=vegetation,
        resample=lambda radius: load_landscape(latitude, longitude, cell_size_m, radius, year=year),
        resample_at=lambda radius, size: load_landscape(latitude, longitude, size, radius, year=year),
        metadata={
            "status": status,
            "elevation_source": dem_source if elevation_count else None,
            "fuel_source": fuel_source if fuel_count else None,
            "elevation_coverage_pct": round(100.0 * int(elevation_count) / elevation.size, 3),
            "fuel_coverage_pct": round(100.0 * fuel_count / vegetation.size, 3),
            "ignition_elevation_m": round(float(center), 1) if np.isfinite(center) else None,
            "ignition_burnable": ignition != "nonburnable" if ignition else None,
            "dominant_vegetation": dominant,
            "vegetation_source": evt_source if dominant else None,
            "fuel_model": "Representative vegetation classes mapped from FBFM40" if fuel_count else None,
        },
    )
