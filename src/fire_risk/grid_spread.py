"""
2D terrain-aware cellular Rothermel fire spread simulator and Monte Carlo
ensemble burn-probability engine.

Uses Dijkstra / Fast-Marching minimum-arrival-time propagation across a 2D
grid where every cell computes its own California DEM elevation, slope, aspect,
vegetation/fuel model, and directional Rothermel (1972) spread rate under
optionally time-varying hourly wind vectors.
"""

from dataclasses import dataclass, replace
from hashlib import blake2b
from time import perf_counter
import heapq
import math
from typing import Dict, Any, List, Optional, Tuple
import numpy as np
from rasterio.features import shapes
from rasterio.transform import from_origin

from ..climate.models import GeographicPoint, AtmosphericConditions
from ..data_ingestion.landscape import LandscapeGrid, MISSING_FUEL
from ..climate.geography import CaliforniaGeography
from .fire_indices import ROTHERMEL_FUEL_MODELS, calculate_rothermel_spread
from .grid_physics import BoundedMemo, forcing

try:
    import _ca_climate_core as _rust_core  # type: ignore[import-not-found]

    RUST_CORE_AVAILABLE = hasattr(_rust_core, "ensemble_grid") and hasattr(_rust_core, "spread_grid")
except ImportError:
    _rust_core = None
    RUST_CORE_AVAILABLE = False

_VEG_ORDER: Tuple[str, ...] = (
    "chaparral",
    "grassland",
    "coniferous_forest",
    "oak_woodland",
    "desert_shrub",
    "agricultural",
)


# 16-connected anisotropic neighbor offsets: (drow, dcol, distance_multiplier, bearing_deg)
# Includes 8 cardinal/diagonal moves + 8 knight's moves (22.5-deg angular resolution)
# to eliminate octagonal grid distortion on elongated wind-driven fires.
_SQRT5 = math.sqrt(5.0)
_NEIGHBORS: List[Tuple[int, int, float, float]] = [
    (-1, 0, 1.0, 0.0),  # N
    (-2, 1, _SQRT5, 26.565051),  # NNE
    (-1, 1, math.sqrt(2), 45.0),  # NE
    (-1, 2, _SQRT5, 63.434949),  # ENE
    (0, 1, 1.0, 90.0),  # E
    (1, 2, _SQRT5, 116.565051),  # ESE
    (1, 1, math.sqrt(2), 135.0),  # SE
    (2, 1, _SQRT5, 153.434949),  # SSE
    (1, 0, 1.0, 180.0),  # S
    (2, -1, _SQRT5, 206.565051),  # SSW
    (1, -1, math.sqrt(2), 225.0),  # SW
    (1, -2, _SQRT5, 243.434949),  # WSW
    (0, -1, 1.0, 270.0),  # W
    (-1, -2, _SQRT5, 296.565051),  # WNW
    (-1, -1, math.sqrt(2), 315.0),  # NW
    (-2, -1, _SQRT5, 333.434949),  # NNW
]


_SpreadRow = Tuple[float, float, float, float, float, float]


def _native_rates(point: GeographicPoint, rows: List[Tuple[float, ...]]) -> List[List[_SpreadRow]]:
    """Batch weather rows and preserve the solver's fuel-ID order."""
    return _rust_core.spread_rates([ROTHERMEL_FUEL_MODELS[veg] for veg in _VEG_ORDER], point.elevation, rows)


def _hourly_weather(conditions, fuel_moisture_pct, time_hours, wind_schedule, diurnal_coupling, hourly=False):
    n_hours = max(1, math.ceil(time_hours)) if hourly or wind_schedule or diurnal_coupling else 1
    for hr_idx in range(n_hours):
        ws = conditions.wind_speed
        wd = conditions.wind_direction
        temp = conditions.temperature
        rh = conditions.humidity
        fm = fuel_moisture_pct

        measured = None
        precip = conditions.precipitation
        if wind_schedule:
            chosen = max(
                (entry for entry in wind_schedule if entry.get("hour", 0) <= hr_idx),
                key=lambda entry: entry.get("hour", 0),
                default={},
            )
            temp = float(chosen.get("temperature", temp))
            rh = float(chosen.get("humidity", rh))
            precip = float(chosen.get("precipitation", precip))
            fm = float(chosen.get("fuel_moisture_pct", fm))
            if "fuel_moisture_pct" in chosen and math.ceil(chosen.get("hour", 0)) == hr_idx:
                measured = fm
            ws = float(chosen.get("wind_speed", ws))
            wd = float(chosen.get("wind_direction", wd))
        elif diurnal_coupling and n_hours > 1:
            # Diurnal fire-weather cycle starting at 13:00 peak afternoon burning
            # Afternoon peak (h=0..4) -> evening moderation (h=5..12)
            phase = math.cos(2.0 * math.pi * (hr_idx - 2.0) / 24.0)
            temp = conditions.temperature + 2.8 * (phase - 0.85)
            rh = max(5.0, min(92.0, conditions.humidity - 6.5 * (phase - 0.85)))
            ws = max(1.0, conditions.wind_speed * (0.88 + 0.14 * phase))
            fm = max(2.5, min(22.0, fuel_moisture_pct - 1.2 * (phase - 0.85)))

        c_hr = AtmosphericConditions(
            temperature=temp,
            humidity=rh,
            pressure=conditions.pressure,
            wind_speed=ws,
            wind_direction=wd,
            precipitation=precip,
            cloud_cover=conditions.cloud_cover,
            visibility=conditions.visibility,
            uv_index=conditions.uv_index,
        )

        yield c_hr, fm, measured


def _build_spread_table(
    ignition_point: GeographicPoint,
    conditions: AtmosphericConditions,
    fuel_moisture_pct: float,
    time_hours: float,
    wind_schedule: Optional[List[Dict[str, float]]] = None,
    diurnal_coupling: bool = False,
    native: bool = False,
) -> List[_SpreadRow]:
    """Precompute (r_head, lb, heading_deg, intensity_kw_m, flame_m, spotting_m) for each (hour, veg)."""
    table: List[_SpreadRow] = []
    weather = []
    for c_hr, fm, _ in _hourly_weather(conditions, fuel_moisture_pct, time_hours, wind_schedule, diurnal_coupling):
        if native and hasattr(_rust_core, "spread_rates"):
            weather.append(
                (c_hr.temperature, c_hr.humidity, c_hr.wind_speed, c_hr.wind_direction, c_hr.precipitation, fm)
            )
            continue

        for veg in _VEG_ORDER:
            res = calculate_rothermel_spread(
                ignition_point,
                c_hr,
                veg,
                fuel_moisture_pct=fm,
                slope_deg=0.0,
                time_hours=1.0,
                include_perimeter=False,
            )
            table.append(
                (
                    float(res["spread_rate_ms"]),
                    float(res["length_to_breadth_ratio"]),
                    float(res["spread_bearing_deg"]),
                    float(res["byram_intensity_kw_m"]),
                    float(res["flame_length_m"]),
                    1000.0 * float(res["max_spotting_km"]),
                )
            )

    if weather:
        return [row for hour in _native_rates(ignition_point, weather) for row in hour]
    return table


MAX_MEMBERS = 1024
MAX_ADDITIONAL_IGNITIONS = 128
_MAX_RADIUS = 100  # Match the API and native TerrainGrid limit (201 × 201).
_MAX_ENSEMBLE_RADIUS = 60
_M2_PER_ACRE = 4046.8564
_NONBURNABLE = len(_VEG_ORDER)
_FUEL_IDS = {name: i for i, name in enumerate((*_VEG_ORDER, "nonburnable"))}


@dataclass
class _Grid:
    point: GeographicPoint
    radius: int
    cell_size: float
    lat: np.ndarray
    lon: np.ndarray
    elevation: Optional[np.ndarray] = None
    vegetation: Optional[np.ndarray] = None

    @property
    def shape(self) -> Tuple[int, int]:
        return len(self.lat), len(self.lon)

    def native_landscape(self):
        if self.elevation is None:
            return None  # Let the native kernel generate its own analytical grid.
        if hasattr(_rust_core, "prepare_raster"):
            return (
                np.asarray(self.elevation, dtype=np.float64).tobytes(),
                np.asarray(self.vegetation, dtype=np.uint8).tobytes(),
            )
        return self.elevation.ravel().tolist(), self.vegetation.ravel().tolist()


def _prepare_grid(
    point: GeographicPoint,
    radius: int,
    cell_size: float,
    native: bool,
    landscape: Optional[LandscapeGrid],
    force_grid: bool = False,
) -> _Grid:
    """Fill missing raster cells with the analytical DEM and vegetation model once per run."""
    if radius < 1 or radius > _MAX_RADIUS or not math.isfinite(cell_size) or cell_size <= 0:
        raise ValueError("Invalid spread grid dimensions")
    offsets = np.arange(-radius, radius + 1) * (cell_size / 111320.0)
    grid = _Grid(
        point,
        radius,
        cell_size,
        point.latitude - offsets,
        point.longitude + offsets / max(math.cos(math.radians(point.latitude)), 0.1),
    )
    if native and landscape is None and not force_grid:
        return grid

    elevation = np.full(grid.shape, np.nan) if landscape is None else np.array(landscape.elevation_m, dtype=float)
    if elevation.shape != grid.shape or (landscape is not None and landscape.vegetation.shape != grid.shape):
        raise ValueError("Landscape dimensions do not match the simulation grid")
    if landscape is not None and math.isfinite(elevation[radius, radius]):
        grid.point = replace(point, elevation=float(elevation[radius, radius]))
    if native and hasattr(_rust_core, "prepare_raster"):
        if landscape is None:
            ids = bytes([MISSING_FUEL]) * elevation.size
        else:
            # Respect caller-edited vegetation on every run. Numeric classes must
            # follow the spread table, independent of the LANDFIRE lookup order.
            labels = {**_FUEL_IDS, None: MISSING_FUEL}
            classes = map(labels.__getitem__, landscape.vegetation.flat)
            ids = np.fromiter(classes, dtype=np.uint8, count=elevation.size).tobytes()
        heights, fuels = _rust_core.prepare_raster(grid.lat.tolist(), grid.lon.tolist(), elevation.tobytes(), ids)
        grid.elevation = np.frombuffer(heights, dtype=np.float64).reshape(grid.shape)
        # Fuel breaks alter only this run, so the unpacked fuel cells must be writable.
        grid.vegetation = np.frombuffer(fuels, dtype=np.uint8).reshape(grid.shape).copy()
        return grid

    vegetation = np.empty(grid.shape, dtype=np.int32)
    for r, lat in enumerate(grid.lat):
        for c, lon in enumerate(grid.lon):
            if not math.isfinite(elevation[r, c]):
                elevation[r, c] = CaliforniaGeography.estimate_elevation(lat, lon)
            fuel = None if landscape is None else landscape.vegetation[r, c]
            if fuel is None:
                fuel = CaliforniaGeography.determine_vegetation_type(GeographicPoint(lat, lon, elevation[r, c]))
            vegetation[r, c] = _FUEL_IDS[fuel]
    grid.elevation, grid.vegetation = elevation, vegetation
    return grid


def _python_spread(
    grid: _Grid,
    table: List[_SpreadRow],
    time_hours: float,
    spotting: bool,
    starts: Optional[List[Tuple[int, int]]] = None,
    *,
    wind_classes=None,
    transport=None,
    save_frontier=False,
    resume=None,
):
    """Compute raw arrival times. Never thin the cells used for model calculations."""
    n = len(grid.lat)
    elev_grid, veg_grid = grid.elevation, grid.vegetation
    center, cell_size_m = grid.radius, grid.cell_size
    # Dijkstra minimum arrival time (seconds)
    max_time_s = time_hours * 3600.0
    arrival = np.full((n, n), math.inf, dtype=np.float64)
    # Simultaneous starts share a queue, an arrival grid and one spotting budget.
    pq: List[Tuple[float, int, int]] = []
    bands = wind_classes[0] if wind_classes else 1
    prior_spots = 0
    last_spot_hour = -1
    outside, outside_seconds = 0, math.inf
    can_resume = True
    if resume:
        data, until, last_spot_hour, prior_spots = resume
        arrival = np.frombuffer(data, dtype=np.float64).reshape(grid.shape).copy()
        pending = np.argwhere(np.isfinite(arrival) & (arrival >= until))
        pq = [(float(arrival[r, c]), int(r), int(c)) for r, c in pending]
        heapq.heapify(pq)
        starts = []
    for r, c in [(center, center)] if starts is None else starts:
        if veg_grid[r, c] != _NONBURNABLE:
            arrival[r, c] = 0.0
            heapq.heappush(pq, (0.0, r, c))
    spots = []

    max_intensity_kw_m = 0.0
    max_flame_m = 0.0

    while pq:
        t_curr, r, c = heapq.heappop(pq)
        if t_curr > arrival[r, c] or t_curr >= max_time_s:
            continue

        hr_idx = min(len(table) // (len(_VEG_ORDER) * bands) - 1, int(t_curr // 3600.0))
        band = wind_classes[1][hr_idx * n * n + r * n + c] if wind_classes else 0
        rate_index = hr_idx * bands + band
        veg = veg_grid[r][c]
        r_head, lb, heading_deg, intensity, flame, spotting_m = table[rate_index * len(_VEG_ORDER) + veg]
        max_intensity_kw_m = max(max_intensity_kw_m, intensity)
        max_flame_m = max(max_flame_m, flame)
        if r_head <= 1e-5:
            continue

        ecc = math.sqrt(max(0.0, 1.0 - 1.0 / (lb**2)))
        z_curr = elev_grid[r, c]

        for dr, dc, dist_mult, bearing in _NEIGHBORS:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < n and 0 <= nc < n):
                continue

            # Knight moves cannot bridge a one-cell-wide fuel barrier.
            if veg_grid[nr, nc] == _NONBURNABLE:
                continue
            if abs(dr) == 2:
                mid = (r + nr) // 2
                if veg_grid[mid, c] == _NONBURNABLE or veg_grid[mid, nc] == _NONBURNABLE:
                    continue
            elif abs(dc) == 2:
                mid = (c + nc) // 2
                if veg_grid[r, mid] == _NONBURNABLE or veg_grid[nr, mid] == _NONBURNABLE:
                    continue
            dist_m = cell_size_m * dist_mult
            # Directional elliptical wind spread rate (exact normalized polar ellipse:
            # 1.0 at head theta=0, 1/LB at flanks, (1-e)/(1+e) at backing)
            theta_diff = math.radians(bearing - heading_deg)
            dir_factor = (1.0 - ecc) / max(1.0 - ecc * math.cos(theta_diff), 1e-6)
            r_dir = r_head * dir_factor

            # Local directional terrain slope effect (uphill accelerates, downhill slows)
            dz = elev_grid[nr, nc] - z_curr
            slope_tan = dz / dist_m
            if slope_tan > 0:
                # Rothermel-style quadratic upslope boost capped at 2.8x
                slope_mult = min(2.8, 1.0 + 4.5 * (slope_tan**1.6))
            else:
                slope_mult = max(0.55, 1.0 + 1.2 * slope_tan)

            eff_rate = max(0.01, r_dir * slope_mult)
            t_next = t_curr + dist_m / eff_rate

            if t_next < arrival[nr, nc] and (save_frontier or t_next <= max_time_s):
                arrival[nr, nc] = t_next
                heapq.heappush(pq, (t_next, nr, nc))

        physical = transport is not None
        if (
            spotting
            and spotting_m >= (100.0 if physical else cell_size_m * 2.2)
            and intensity >= 1500
            and hr_idx > last_spot_hour
            and prior_spots + len(spots) < 12
        ):
            distance = spotting_m if physical else min(spotting_m, cell_size_m * center * 0.75)
            speed = transport[rate_index] if physical else 8.0
            if physical:
                last_spot_hour = hr_idx
            for offset, fraction in ((-10, 0.72), (0, 1.0), (10, 0.78)):
                landing = t_curr + 420 + (distance * fraction if physical else distance) / speed
                if landing > max_time_s:
                    can_resume = False
                    continue
                last_spot_hour = hr_idx
                angle = math.radians(heading_deg + offset)
                cells = distance * fraction / cell_size_m
                sr, sc = r - round(cells * math.cos(angle)), c + round(cells * math.sin(angle))
                if not (0 <= sr < n and 0 <= sc < n):
                    if physical:
                        outside += 1
                        outside_seconds = min(outside_seconds, landing)
                    continue
                if veg_grid[sr, sc] != _NONBURNABLE and landing < arrival[sr, sc]:
                    arrival[sr, sc] = landing
                    heapq.heappush(pq, (landing, sr, sc))
                    spots.append(
                        (grid.lat[r], grid.lon[c], grid.lat[sr], grid.lon[sc], landing / 3600, distance * fraction)
                    )
    return {
        "arrival": arrival,
        "intensity": max_intensity_kw_m,
        "flame": max_flame_m,
        "spots": spots,
        "last_spot_hour": last_spot_hour,
        "spots_outside_grid": outside,
        "outside_seconds": outside_seconds,
        "can_resume": can_resume,
    }


def _mask_feature(mask: np.ndarray, grid: _Grid, time_hours: float, label: str) -> Dict[str, Any]:
    """Polygonize cell edges, including holes and isolated spot fires. Empty masks have null geometry."""
    dy = grid.cell_size / 111320.0
    dx = dy / max(math.cos(math.radians(grid.point.latitude)), 0.1)
    transform = from_origin(grid.lon[0] - dx / 2, grid.lat[0] + dy / 2, dx, dy)
    count = int(mask.sum())
    geometry = None
    if count:
        polygons = []
        for shape, _ in shapes(mask.astype(np.uint8), mask=mask, connectivity=4, transform=transform):
            # GDAL versions differ in winding. RFC 7946 uses counterclockwise exteriors.
            rings = []
            for index, ring in enumerate(shape["coordinates"]):
                signed = sum((x1 - x2) * (y1 + y2) for (x1, y1), (x2, y2) in zip(ring, ring[1:]))
                rings.append(ring if (signed > 0) == (index == 0) else ring[::-1])
            polygons.append(rings)
        if len(polygons) == 1:
            geometry = {"type": "Polygon", "coordinates": polygons[0]}
        else:
            geometry = {"type": "MultiPolygon", "coordinates": polygons}
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {"label": label, "time_hours": time_hours, "cell_count": count},
    }


def _cell_offset(grid: _Grid, point: GeographicPoint) -> Tuple[float, float]:
    """Continuous row and column offsets relative to the primary ignition."""
    scale = 111320.0 / grid.cell_size
    row = (grid.point.latitude - point.latitude) * scale
    col = (point.longitude - grid.point.longitude) * scale * max(math.cos(math.radians(grid.point.latitude)), 0.1)
    return row, col


def _apply_breaks(grid: _Grid, fuel_breaks: List[Tuple[GeographicPoint, float]]) -> int:
    """Apply idealized treatment circles to this run's fuel copy only."""
    rows, cols = np.ogrid[-grid.radius : grid.radius + 1, -grid.radius : grid.radius + 1]
    mask = np.zeros(grid.shape, dtype=bool)
    for point, radius_m in fuel_breaks:
        row, col = _cell_offset(grid, point)
        mask |= (rows - row) ** 2 + (cols - col) ** 2 <= (radius_m / grid.cell_size) ** 2
    mask &= grid.vegetation != _NONBURNABLE
    grid.vegetation[mask] = _NONBURNABLE
    return int(mask.sum())


def _start_cells(grid: _Grid, extra: List[GeographicPoint]):
    """Snap observations to cell centers. Never clamp distant starts to the edge."""
    starts = []
    seen = set()
    outside = blocked = duplicate = 0
    for point in [grid.point, *extra]:
        row, col = _cell_offset(grid, point)
        if max(abs(row), abs(col)) >= grid.radius + 0.5:
            outside += 1
            continue
        cell = grid.radius + round(row), grid.radius + round(col)
        if cell in seen:
            duplicate += 1
            continue
        seen.add(cell)
        # The analytical native grid fills vegetation while propagating.
        if grid.vegetation is not None and grid.vegetation[cell] == _NONBURNABLE:
            blocked += 1
        else:
            starts.append(cell)
    return starts, {
        "ignitions_used": len(starts),
        "ignitions_outside_grid": outside,
        "ignitions_nonburnable": blocked,
        "ignitions_duplicate": duplicate,
    }


def _boundary_hour(arrival: np.ndarray, time_hours: float) -> Optional[float]:
    """First cumulative frame touching an outermost cell, including a fractional final frame."""
    edge = min(arrival[0].min(), arrival[-1].min(), arrival[:, 0].min(), arrival[:, -1].min())
    if edge > time_hours * 3600:
        return None
    return min(time_hours, max(1, math.ceil(float(edge) / 3600)))


_TERRAIN = BoundedMemo()
_FRONTIERS = BoundedMemo()


def _terrain_snapshot(point, center, size, native, landscape):
    """Cache immutable terrain. A caller can change either input array between requests."""
    digest = None
    if landscape is not None:
        h = blake2b(np.asarray(landscape.elevation_m, dtype=np.float64).tobytes())
        labels = {**_FUEL_IDS, None: MISSING_FUEL}
        h.update(np.fromiter(map(labels.__getitem__, landscape.vegetation.flat), dtype=np.uint8).tobytes())
        digest = h.digest(), landscape.elevation_m.shape, landscape.vegetation.shape
    key = point.latitude, point.longitude, point.elevation, center, size, native, digest
    grid = _TERRAIN.get(key)
    reused = grid is not None
    if grid is None:
        grid = _prepare_grid(replace(point), center, size, native, landscape, force_grid=True)
        _TERRAIN.put(key, grid)
    # Treatment edits on a returned copy must not affect later requests.
    return replace(grid, vegetation=grid.vegetation.copy()), key, grid.vegetation.size if reused else 0


def _solve(grid, starts, table, classes, transport, hours, spotting, native, packed, terrain_key):
    """Continue the exact priority queue iff its inputs match across the completed prefix."""
    opts = {}
    if classes is not None:
        bands = len(table) // (len(classes) * len(_VEG_ORDER))
        opts["wind_classes"] = (bands, classes.tobytes())
    if transport is not None:
        opts["transport"] = transport
    cached, elapsed = None, None
    if terrain_key is not None:
        opts["save_frontier"] = True
        key = (
            terrain_key,
            grid.vegetation.tobytes(),
            tuple(starts),
            spotting,
            classes is not None,
            transport is not None,
        )

        def signature(duration):
            # A static one-row forcing also fixes the spotting budget across all hours.
            count = math.ceil(duration)
            rows = count * (bands if classes is not None else 1)
            wind = blake2b(classes[:count].tobytes()).digest() if classes is not None else None
            return table[: rows * len(_VEG_ORDER)], wind, transport[:rows] if transport else None

        previous = _FRONTIERS.get(key)
        if previous:
            until, prior_inputs, old = previous
            if until <= hours and prior_inputs == signature(until):
                if until == hours:
                    return old, until
                if old["can_resume"]:
                    cached, elapsed = old, until
                    opts["resume"] = (old["arrival"], until * 3600.0, old["last_spot_hour"], len(old["spots"]))

    if native:
        result = _rust_core.spread_grid(
            grid.point.latitude,
            grid.point.longitude,
            hours,
            grid.cell_size,
            grid.radius,
            table,
            spotting,
            grid.native_landscape(),
            **({"starts": starts, "packed": True} if packed else {}),
            **opts,
        )
        if grid.vegetation is None:
            if packed:
                grid.elevation = np.frombuffer(result["elevation"], dtype=np.float64).reshape(grid.shape)
                grid.vegetation = np.frombuffer(result["vegetation"], dtype=np.uint8).reshape(grid.shape)
            else:
                grid.elevation = np.asarray(result["elevation"]).reshape(grid.shape)
                grid.vegetation = np.asarray(result["vegetation"]).reshape(grid.shape)
    else:
        result = _python_spread(grid, table, hours, spotting, starts, **opts)

    if terrain_key is not None:
        if cached:
            result["spots"] = cached["spots"] + result["spots"]
            for field in ("intensity", "flame"):
                result[field] = max(result[field], cached[field])
            result["spots_outside_grid"] += cached["spots_outside_grid"]
            result["outside_seconds"] = min(result["outside_seconds"], cached["outside_seconds"])
        if not native:
            result["arrival"] = result["arrival"].tobytes()
        result.pop("elevation", None)
        result.pop("vegetation", None)
        _FRONTIERS.put(key, (hours, signature(hours), result))
    return result, elapsed


def simulate_2d_terrain_fire_spread(
    ignition_point: GeographicPoint,
    conditions: AtmosphericConditions,
    time_hours: float = 6.0,
    cell_size_m: float = 150.0,
    grid_radius_cells: int = 32,
    fuel_moisture_pct: float = 6.0,
    wind_schedule: Optional[List[Dict[str, float]]] = None,
    use_rust: bool = True,
    enable_spotting: bool = True,
    diurnal_coupling: bool = False,
    landscape: Optional[LandscapeGrid] = None,
    auto_expand: bool = True,
    additional_ignitions: Optional[List[GeographicPoint]] = None,
    fuel_breaks: Optional[List[Tuple[GeographicPoint, float]]] = None,
    dynamic_moisture: bool = False,
    terrain_wind: bool = False,
    physical_spotting: bool = False,
    adaptive_resolution: bool = False,
    incremental: bool = False,
    return_arrival_grid: bool = False,
) -> Dict[str, Any]:
    """Expand a clipped run and optionally adapt its resolution. Use only the final arrival grid for every frame."""
    if not math.isfinite(time_hours) or time_hours <= 0:
        raise ValueError("Spread duration must be positive and finite")
    started = perf_counter()
    extra = additional_ignitions or []
    if len(extra) > MAX_ADDITIONAL_IGNITIONS:
        raise ValueError("At most 128 additional ignitions are supported")
    # Older extensions support a single ignition and ordinary list inputs.
    packed = hasattr(_rust_core, "MAX_IGNITIONS")
    native = use_rust and RUST_CORE_AVAILABLE and (packed or not extra)
    center = grid_radius_cells
    coverage = landscape.metadata if landscape is not None else None
    if coverage and coverage.get("status") == "unavailable":
        # Both layers are absent. Keep the unavailable label on the analytical fallback.
        landscape = None

    physical_spotting = bool(enable_spotting and physical_spotting)
    if (terrain_wind or physical_spotting or incremental) and not hasattr(_rust_core, "GRID_PHYSICS"):
        native = False  # Earlier kernels lack the local-wind, flight and resumption contract.
    initial_size = cell_size_m
    resolution = "unchanged"
    reused_cells = 0
    initial_edge = None
    first = True
    physics = {
        "dynamic_moisture": dynamic_moisture,
        "terrain_wind": terrain_wind,
        "physical_spotting": physical_spotting,
        "moisture_history": [],
        "wind_speed_factor_min": 1.0,
        "wind_speed_factor_max": 1.0,
    }
    weather = None
    if dynamic_moisture or terrain_wind or physical_spotting:
        weather = list(
            _hourly_weather(
                conditions,
                fuel_moisture_pct,
                time_hours,
                wind_schedule,
                diurnal_coupling,
                hourly=dynamic_moisture or physical_spotting,
            )
        )
    classes = transport = table_point = None
    while True:
        terrain_key = None
        if incremental:
            grid, terrain_key, reused = _terrain_snapshot(ignition_point, center, cell_size_m, native, landscape)
            reused_cells += reused
        else:
            grid = _prepare_grid(
                ignition_point, center, cell_size_m, native, landscape, force_grid=bool(fuel_breaks) or terrain_wind
            )
        treated = _apply_breaks(grid, fuel_breaks) if fuel_breaks else 0
        if weather is not None:
            table, classes, transport, details = forcing(
                grid, weather, _VEG_ORDER, dynamic_moisture, terrain_wind, physical_spotting
            )
            physics.update(details)
        elif grid.point != table_point:
            table = _build_spread_table(
                grid.point, conditions, fuel_moisture_pct, time_hours, wind_schedule, diurnal_coupling, native
            )
            table_point = grid.point
        starts, counts = _start_cells(grid, extra)
        generated = grid.vegetation is None
        result, resumed = _solve(
            grid, starts, table, classes, transport, time_hours, enable_spotting, native, packed, terrain_key
        )
        if generated:
            _, counts = _start_cells(grid, extra)
        raw = result["arrival"]
        arrival = (np.frombuffer(raw, dtype=np.float64) if isinstance(raw, bytes) else np.asarray(raw)).reshape(
            grid.shape
        )
        edge_hour = _boundary_hour(arrival, time_hours)
        physics["spots_outside_grid"] = result.get("spots_outside_grid", 0)
        if physics["spots_outside_grid"]:
            outside_hour = math.ceil(result["outside_seconds"] / 3600.0)
            edge_hour = min(time_hours, edge_hour or time_hours, outside_hour)
        if first:
            initial_edge, first = edge_hour, False
        clipped = edge_hour is not None or counts["ignitions_outside_grid"]
        if not clipped:
            reason = "contained"
        elif not auto_expand:
            reason = "disabled"
        elif center == _MAX_RADIUS:
            reason = "radius_cap"
        elif landscape is not None:
            larger = landscape.expanded(_MAX_RADIUS)
            if larger is None:
                reason = "landscape_limit"
            else:
                landscape, coverage = larger, larger.metadata
                center = _MAX_RADIUS
                continue
        else:
            center = min(2 * center, _MAX_RADIUS)
            continue

        # One global regrid per simulation. Always solve again on the new
        # lattice. Never interpolate a fire perimeter or invent mapped pixels.
        if not adaptive_resolution or resolution != "unchanged":
            break
        if reason == "landscape_limit":
            resolution = "landscape_limit"
            break
        if reason == "radius_cap" and cell_size_m < 1000:
            target = center, min(1000.0, cell_size_m * 2), "coarsened"
        elif reason == "contained" and center <= 50 and cell_size_m >= 60 and starts:
            burned = np.argwhere(arrival <= time_hours * 3600)
            if np.max(np.abs(burned - center)) > 0.75 * center:
                break
            # Keep the geographic footprint identical on an odd grid.
            radius = 3 * center + 1 if 3 * center + 1 <= _MAX_RADIUS and cell_size_m >= 90 else 2 * center
            target = (radius, cell_size_m * (2 * center + 1) / (2 * radius + 1), "refined")
        else:
            break
        if landscape is not None:
            replacement = landscape.expanded(target[0], target[1])
            if replacement is None:
                resolution = "landscape_limit"
                break
            landscape, coverage = replacement, replacement.metadata
        center, cell_size_m, resolution = target

    grid_status = {
        "auto_expand": auto_expand,
        "adaptive_resolution": adaptive_resolution,
        "initial_cell_size_m": initial_size,
        "resolution_change": resolution,
        "incremental": incremental,
        "reused_cells": reused_cells,
        "resumed_from_hour": resumed,
        "initial_radius_cells": grid_radius_cells,
        "final_radius_cells": center,
        "max_radius_cells": _MAX_RADIUS,
        "expanded": (2 * center + 1) * cell_size_m > (2 * grid_radius_cells + 1) * initial_size + 1e-6,
        "boundary_reached": edge_hour is not None,
        "first_boundary_hour": edge_hour,
        "initial_boundary_hour": initial_edge,
        "initial_boundary_reached": initial_edge is not None,
        "at_cap": center == _MAX_RADIUS,
        "stop_reason": reason,
        "treated_cells": treated,
        **counts,
    }
    isochrones = []
    for hr in range(1, math.ceil(time_hours) + 1):
        end = min(hr, time_hours)
        mask = arrival <= end * 3600
        isochrones.append(
            {
                "hour": end,
                "boundary_reached": edge_hour is not None and end >= edge_hour,
                "burned_acres": round(int(mask.sum()) * cell_size_m**2 / _M2_PER_ACRE, 2),
                "geojson": _mask_feature(mask, grid, end, f"{end:g}h"),
            }
        )

    final = isochrones[-1]["geojson"]
    perimeter = {**final, "properties": {**final["properties"], "label": "burned_perimeter"}}
    burned_cells = final["properties"]["cell_count"]
    rs, cs = np.where(arrival <= time_hours * 3600)
    stride = max(1, math.ceil(burned_cells / 120))
    sample = [
        {
            "lat": round(float(grid.lat[r]), 5),
            "lon": round(float(grid.lon[c]), 5),
            "arrival_hours": round(float(arrival[r, c] / 3600), 2),
            "elevation_m": round(float(grid.elevation[r, c]), 1),
            "vegetation": _VEG_ORDER[grid.vegetation[r, c]],
        }
        for r, c in zip(rs[::stride], cs[::stride])
    ]
    spots = [
        {
            "src_lat": round(float(src_lat), 5),
            "src_lon": round(float(src_lon), 5),
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "arrival_hours": round(float(hour), 2),
            "distance_m": round(float(distance), 1),
        }
        for src_lat, src_lon, lat, lon, hour, distance in result["spots"]
    ]

    return {
        "model": "2d_terrain_rothermel_dijkstra_16dir",
        "physics": physics,
        **({"arrival_seconds": np.where(arrival <= time_hours * 3600, arrival, np.inf)} if return_arrival_grid else {}),
        "engine": "rust_pyo3" if native else "python",
        "directions": len(_NEIGHBORS),
        "compute_time_ms": round((perf_counter() - started) * 1000, 2),
        "ignition_point": {
            "latitude": ignition_point.latitude,
            "longitude": ignition_point.longitude,
            "elevation_m": round(float(grid.elevation[center, center]), 1),
        },
        "time_hours": time_hours,
        "cell_size_m": cell_size_m,
        "grid_dimension": len(grid.lat),
        "grid_status": grid_status,
        "burned_cells": burned_cells,
        "burned_area_m2": round(burned_cells * cell_size_m**2, 1),
        "burned_area_acres": isochrones[-1]["burned_acres"],
        "max_byram_intensity_kw_m": round(result["intensity"], 1),
        "max_flame_length_m": round(result["flame"], 2),
        "perimeter_geojson": perimeter,
        "isochrones": isochrones,
        "arrival_sample": sample,
        "spot_fires": spots,
        **({"landscape": coverage} if coverage is not None else {}),
    }


def _area_histogram(samples: np.ndarray) -> List[Dict[str, Any]]:
    """Represent constant runs with one bin, including a wholly nonburnable landscape."""
    if samples.min() == samples.max():
        value = float(samples[0])
        return [{"lower_acres": value, "upper_acres": value, "count": len(samples)}]
    counts, edges = np.histogram(samples, bins=min(12, math.ceil(math.sqrt(len(samples)))))
    return [
        {"lower_acres": float(edges[i]), "upper_acres": float(edges[i + 1]), "count": int(count)}
        for i, count in enumerate(counts)
    ]


def _edge_contact(counts: np.ndarray) -> bool:
    """One member at the edge suffices, even below the lowest displayed contour."""
    return bool(counts[0].any() or counts[-1].any() or counts[:, 0].any() or counts[:, -1].any())


def _ensemble_masks(
    grid: _Grid, tables: List[List[_SpreadRow]], time_hours: float, native: bool, *, probe: bool = False
) -> Optional[Tuple[np.ndarray, List[int]]]:
    if native:
        result = _rust_core.ensemble_grid(
            grid.point.latitude,
            grid.point.longitude,
            time_hours,
            grid.cell_size,
            grid.radius,
            tables,
            grid.native_landscape(),
            **({"probe": probe} if hasattr(_rust_core, "MAX_ENSEMBLE_MEMBERS") else {}),
        )
        if result is None:
            return None
        flat_counts, totals = result
        return np.asarray(flat_counts).reshape(grid.shape), totals

    counts = np.zeros(grid.shape, dtype=np.int32)
    totals = []
    for table in tables:
        arrival = _python_spread(grid, table, time_hours, spotting=False)["arrival"]
        burned = arrival <= time_hours * 3600
        if probe and _edge_contact(burned):
            # The analytical rerun is guaranteed. Avoid computing discarded members.
            return None
        totals.append(int(burned.sum()))
        counts += burned
    return counts, totals


def run_monte_carlo_fire_ensemble(
    ignition_point: GeographicPoint,
    base_conditions: AtmosphericConditions,
    time_hours: float = 6.0,
    n_members: int = 48,
    cell_size_m: float = 150.0,
    grid_radius_cells: int = 28,
    seed: int = 42,
    use_rust: bool = True,
    landscape: Optional[LandscapeGrid] = None,
    auto_expand: bool = True,
    return_probability_grid: bool = False,
) -> Dict[str, Any]:
    """Count the full burned masks. Acreage percentiles and cell probabilities are distinct."""
    if not 1 <= n_members <= MAX_MEMBERS:
        raise ValueError(f"Ensembles require 1 to {MAX_MEMBERS} members")
    if grid_radius_cells > _MAX_ENSEMBLE_RADIUS:
        raise ValueError("Ensemble grid radius cannot exceed 60 cells")
    if not math.isfinite(time_hours) or time_hours <= 0:
        raise ValueError("Spread duration must be positive and finite")
    started = perf_counter()
    native = use_rust and RUST_CORE_AVAILABLE
    coverage = landscape.metadata if landscape is not None else None
    if coverage and coverage.get("status") == "unavailable":
        landscape = None
    grid = _prepare_grid(ignition_point, grid_radius_cells, cell_size_m, native, landscape)
    ignition_point = grid.point
    rng = np.random.default_rng(seed)
    # Keep the v2.7 row-major stream of five independent draws per member.
    draws = rng.normal([1, 0, 0, 0, 0], [0.22, 22, 2, 5, 1.2], size=(n_members, 5))
    members = []
    for speed, direction, temperature, humidity, moisture in draws.tolist():
        ws = max(0.5, base_conditions.wind_speed * speed)
        wd = (base_conditions.wind_direction + direction) % 360.0
        temp = base_conditions.temperature + temperature
        rh = max(4.0, min(95.0, base_conditions.humidity + humidity))
        fm = max(2.5, min(22.0, 4.0 + 0.15 * rh + moisture))
        members.append((temp, rh, ws, wd, base_conditions.precipitation, fm))
    if native and hasattr(_rust_core, "spread_rates"):
        tables = _native_rates(ignition_point, members)
    else:
        tables = []
        for temp, rh, ws, wd, _, fm in members:
            conditions = replace(base_conditions, temperature=temp, humidity=rh, wind_speed=ws, wind_direction=wd)
            tables.append(_build_spread_table(ignition_point, conditions, fm, time_hours))

    # Reuse every perturbed member table in the same order. Only grid extent changes.
    can_expand = auto_expand and grid_radius_cells < _MAX_ENSEMBLE_RADIUS
    masks = _ensemble_masks(grid, tables, time_hours, native, probe=can_expand and landscape is None)
    initial_contact = masks is None or _edge_contact(masks[0])
    if can_expand and initial_contact:
        wider = landscape.expanded(_MAX_ENSEMBLE_RADIUS) if landscape is not None else None
        if landscape is None or wider is not None:
            grid = _prepare_grid(ignition_point, _MAX_ENSEMBLE_RADIUS, cell_size_m, native, wider)
            if wider is not None:
                coverage = wider.metadata
            masks = _ensemble_masks(grid, tables, time_hours, native)

    assert masks is not None  # Only an analytical probe can exit early.
    counts, totals = masks
    contact = _edge_contact(counts)
    at_cap = grid.radius == _MAX_ENSEMBLE_RADIUS
    if not contact:
        reason = "contained"
    elif not auto_expand:
        reason = "disabled"
    elif at_cap:
        reason = "radius_cap"
    else:
        reason = "landscape_limit"

    ignited = bool(counts[grid.radius, grid.radius])
    grid_status = {
        "auto_expand": auto_expand,
        "initial_radius_cells": grid_radius_cells,
        "final_radius_cells": grid.radius,
        "max_radius_cells": _MAX_ENSEMBLE_RADIUS,
        "expanded": grid.radius > grid_radius_cells,
        "boundary_reached": contact,
        "initial_boundary_reached": initial_contact,
        # Both engines aggregate final masks only, without per-member arrival hours.
        "first_boundary_hour": None,
        "initial_boundary_hour": None,
        "at_cap": at_cap,
        "stop_reason": reason,
        "treated_cells": 0,
        "ignitions_used": int(ignited),
        "ignitions_nonburnable": int(not ignited),
        "ignitions_outside_grid": 0,
        "ignitions_duplicate": 0,
    }

    contours = {}
    for label, pct in (("p10_outer", 10), ("p50_median", 50), ("p90_core", 90)):
        mask = counts * 100 >= n_members * pct
        feature = _mask_feature(mask, grid, time_hours, label)
        feature["properties"]["threshold"] = pct / 100
        contours[label] = feature

    areas = np.asarray(totals) * (cell_size_m**2 / _M2_PER_ACRE)
    samples = np.round(areas, 2)
    return {
        "engine": "rust_pyo3_rayon" if native else "python",
        "directions": len(_NEIGHBORS),
        "compute_time_ms": round((perf_counter() - started) * 1000, 2),
        "ensemble_members": n_members,
        "time_hours": time_hours,
        "cell_size_m": cell_size_m,
        "grid_dimension": len(grid.lat),
        "grid_status": grid_status,
        "seed": seed,
        "ignition_point": {"latitude": ignition_point.latitude, "longitude": ignition_point.longitude},
        "burned_area_acres_stats": {
            "p10": round(float(np.percentile(areas, 10)), 2),
            "p50_median": round(float(np.percentile(areas, 50)), 2),
            "p90": round(float(np.percentile(areas, 90)), 2),
            "mean": round(float(np.mean(areas)), 2),
            "max": round(float(np.max(areas)), 2),
        },
        "burned_area_acres_samples": samples.tolist(),
        "burned_area_acres_histogram": _area_histogram(samples),
        "probability_contours_geojson": contours,
        **({"probability_grid": (counts / n_members).tolist()} if return_probability_grid else {}),
        **({"landscape": coverage} if coverage is not None else {}),
    }
