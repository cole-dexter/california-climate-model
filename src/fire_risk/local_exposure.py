"""What-if spread toward a neighborhood using a static, local California surface.

The scenario starts from one hypothetical point. It has no observed front, no
suppression model, no structure model and no calibrated probability of arrival.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from io import BytesIO
import math
from threading import BoundedSemaphore

import httpx
import numpy as np
from rasterio.warp import transform

from . import front, local_outlook as local, local_discovery as ld
from ..climate.models import GeographicPoint
from ..data_ingestion import blend
from ..data_ingestion.landscape import LandscapeGrid

SHA = "5027a1504e251e2a477c2666489a715ca36d751a428b1a107994445646e3ff71"
CELL = 250
RADIUS = 50
BUFFER_M = 1000
MAX_RANGE_M = 10000
MEMBERS = 12
HOURS = 6
LOCK = BoundedSemaphore(1)
NOTICE = (
    "What-if experiment only. A hypothetical point ignition, sampled 2016 fuels and perturbed forecast winds "
    "cannot reconstruct an active fire or predict arrival at your home. Never use this for evacuation timing."
)


@lru_cache(maxsize=1)
def _surface():
    raw = (local.DATA / "ca_surface.npz").read_bytes()
    if blend.digest(raw) != SHA:
        raise ValueError("Scenario grid checksum mismatch")
    return raw


@lru_cache(maxsize=12)
def _block(row, col):
    with np.load(BytesIO(_surface()), allow_pickle=False) as archive:
        key = f"{row}_{col}"
        if f"h{key}" not in archive:
            return None
        return archive[f"h{key}"], archive[f"f{key}"], archive["families"]


@dataclass
class Domain:
    point: GeographicPoint
    grid: LandscapeGrid
    x: float
    y: float
    rotation: float

    def target(self, east, north):
        row, col = np.indices(self.grid.elevation_m.shape)
        center = len(row) // 2
        return np.hypot(self.x + (col - center) * CELL - east, self.y + (center - row) * CELL - north) <= BUFFER_M

    def in_range(self, east, north):
        return max(abs(self.x - east), abs(self.y - north)) + BUFFER_M <= (len(self.grid.elevation_m) // 2) * CELL


def domain(latitude, longitude):
    """Clip to a square of contiguous mapped terrain. Never fill missing fuel with zero hazard."""
    if not local.model().locate(latitude, longitude):
        raise ValueError("outside_mask")
    _, x, y = local.tile_xy(latitude, longitude)
    row, col = math.floor((500000 - y) / CELL), math.floor((x + 400000) / CELL)
    north, west = row - RADIUS, col - RADIUS
    size = RADIUS * 2 + 1
    height = np.zeros((size, size), np.int16)
    fuel = np.zeros((size, size), np.uint8)
    labels = None
    for i in range(north // 400, (north + size - 1) // 400 + 1):
        for j in range(west // 400, (west + size - 1) // 400 + 1):
            data = _block(i, j)
            if data is None:
                continue
            h, f, labels = data
            top, left = i * 400 - north, j * 400 - west
            out = np.s_[max(0, top) : min(size, top + 400), max(0, left) : min(size, left + 400)]
            region = np.s_[max(0, -top) : min(400, size - top), max(0, -left) : min(400, size - left)]
            height[out] = h[region]
            fuel[out] = f[region]
    if labels is None or not fuel[RADIUS, RADIUS]:
        raise ValueError("unknown_fuel")
    if labels[fuel[RADIUS, RADIUS]] == "nonburnable":
        raise ValueError("nonburnable_origin")
    missing = np.argwhere((height == 0) | (fuel == 0))
    radius = RADIUS if not len(missing) else int(np.abs(missing - RADIUS).max(axis=1).min()) - 1
    if radius < 8:
        raise ValueError("missing_surface")
    span = slice(RADIUS - radius, RADIUS + radius + 1)
    elevation = (height[span, span].astype(float) - 21) * 5.0
    vegetation = labels[fuel[span, span]].astype(object)
    grid = LandscapeGrid(elevation, vegetation, {"status": "available", "fuel_year": 2016})
    # Rotate true east/north into the projected grid at the origin.
    xs, ys = transform("EPSG:4326", "EPSG:3310", [longitude], [latitude + 0.001])
    angle = math.atan2(x - xs[0], ys[0] - y)
    return Domain(
        GeographicPoint(latitude, longitude, float(elevation[radius, radius])),
        grid,
        (col + 0.5) * CELL - 400000,
        500000 - (row + 0.5) * CELL,
        angle,
    )


def forcing(raw, offset):
    """Use only this issue's own +6 h through +54 h guidance."""
    if not 0 <= offset <= 48 - HOURS:
        raise ValueError("weather_window")
    days = np.stack([raw[:, :9], raw[:, 8:]])
    dynamic = ld.weather(days, np.zeros(2)).reshape(16, -1)
    sequence = []
    for h in range(offset, offset + HOURS):
        w = dict(zip(ld.DYNAMIC, dynamic[h // 3].tolist()))
        t = w["temp_c"]
        saturation = 0.6108 * math.exp(17.27 * t / (t + 237.3))
        sequence.append(
            dict(
                east=w["eastward"],
                north=w["northward"],
                temperature=t,
                humidity=float(np.clip(100 * (1 - w["vpd_kpa"] / saturation), 0, 100)),
                rain=w["rain_mm"] / 6,
            )
        )
    return sequence


def members(d, weather, *, native=True):
    if len(weather) != HOURS:
        raise ValueError("Expected a six hour scenario")
    rng = np.random.default_rng(1902)
    result = []
    for seed in range(MEMBERS):
        multiplier = float(np.clip(rng.lognormal(0, 0.25), 0.5, 2))
        theta = d.rotation + math.radians(float(np.clip(rng.normal(0, 20), -60, 60)))
        dead = float(np.clip(7 * rng.lognormal(0, 0.35), 3, 18))
        live = float(np.clip(85 * rng.lognormal(0, 0.20), 45, 160))
        c, s = multiplier * math.cos(theta), multiplier * math.sin(theta)
        fields = [dict(w, east=c * w["east"] - s * w["north"], north=s * w["east"] + c * w["north"]) for w in weather]
        arrival, hist = front.spread(
            d.point,
            d.grid,
            CELL,
            fields,
            dead=dead,
            live=live,
            spotting=True,
            wind_following=True,
            elliptical=True,
            seed=seed + 102,
            native=native,
        )
        boundary = min(arrival[0].min(), arrival[-1].min(), arrival[:, 0].min(), arrival[:, -1].min())
        # Ember exits are recorded by hour. Censor conservatively from the start of that hour.
        exit_time = min([boundary, *[(r["hour"] - 1) * 3600 for r in hist if r["off_grid_landings"]]])
        result.append((arrival, exit_time))
    return result


def summarize(runs, target, seconds):
    """A crossing after truncation is unresolved. Never call a right-censored run a miss."""
    if not target.any() or not 0 < seconds <= HOURS * 3600:
        raise ValueError("outside_domain")
    hit = unknown = 0
    for arrival, exit_time in runs:
        first = arrival[target].min()
        if first <= seconds and first < exit_time:
            hit += 1
        elif exit_time <= seconds:
            unknown += 1
    return dict(
        reached=hit,
        unresolved=unknown,
        not_reached_in_window=len(runs) - hit - unknown,
        fraction_low=hit / len(runs),
        fraction_high=(hit + unknown) / len(runs),
    )


def _weather(d):
    m = local.model()
    i = m.locate(d.point.latitude, d.point.longitude)[0]
    if m.grid["distance"][i] > ld.SITE_LIMIT_M:
        raise ValueError("distant_station")
    site = str(m.grid["site"][i])
    now = local.utcnow()
    # Use the latest cycle covering the next complete hour. No interpolation across cycles.
    day = now.date()
    start = ld.intervals(day)[0]
    if now < start:
        day -= timedelta(days=1)
        start = ld.intervals(day)[0]
    meta, records = blend.read_cycle(day, m.stations)
    now = local.utcnow()
    local.cycle_clocks(meta, day, now)
    offset = math.ceil((now - start).total_seconds() / 3600)
    if site not in records:
        raise ValueError("missing_station")
    return forcing(records[site], offset), dict(
        start=(start + timedelta(hours=offset)).isoformat(),
        station=site,
        distance_from_tile_center_km=round(float(m.grid["distance"][i]) / 1000, 2),
        source=meta,
    )


def scenario(latitude, longitude, origin_latitude, origin_longitude):
    info = dict(
        notice=NOTICE,
        notifications=False,
        surface="LANDFIRE 2016 fuel families and Mapzen terrain samples",
        spacing_m=CELL,
        buffer_m=BUFFER_M,
        max_distance_km=MAX_RANGE_M / 1000,
        results=None,
    )
    m = local.model()
    if not m.locate(latitude, longitude) or not m.locate(origin_latitude, origin_longitude):
        return dict(info, status="outside_mask")
    _, x, y = local.tile_xy(latitude, longitude)
    _, u, v = local.tile_xy(origin_latitude, origin_longitude)
    distance = math.hypot(x - u, y - v)
    info["distance_km"] = round(distance / 1000, 2)
    if distance > MAX_RANGE_M:
        return dict(info, status="outside_domain")
    if distance <= BUFFER_M + CELL / math.sqrt(2):
        return dict(info, status="overlapping_origin")
    if not LOCK.acquire(blocking=False):
        return dict(info, status="busy")
    try:
        try:
            d = domain(origin_latitude, origin_longitude)
            if not d.in_range(x, y):
                return dict(info, status="outside_domain")
            weather, clocks = _weather(d)
            runs = members(d, weather)
        except (KeyError, OSError, httpx.HTTPError, TypeError, ValueError, OverflowError) as exc:
            code = str(exc)
            return dict(
                info,
                status=code
                if code
                in {
                    "distant_station",
                    "missing_station",
                    "nonburnable_origin",
                    "unknown_fuel",
                    "missing_surface",
                    "weather_window",
                }
                else "inputs_unavailable",
            )
        target = d.target(x, y)
        frames = [dict(hour=h, **summarize(runs, target, h * 3600)) for h in (1, 3, 6)]
        info.update(
            status="modeled",
            members=len(runs),
            results=frames,
            **clocks,
            grid_size=len(target),
            target_offset_km=[(x - d.x) / 1000, (y - d.y) / 1000],
            assumptions="Wind speed and direction, live and dead moisture and ember transport vary. "
            "Unresolved paths left the modeled area before reaching the neighborhood.",
        )
        return info
    finally:
        LOCK.release()
