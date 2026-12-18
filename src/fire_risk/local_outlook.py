"""Small, location-private discovery outlook. No addresses go to the weather provider."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path

import httpx
import numpy as np
from rasterio.warp import transform

from . import local_discovery as ld
from ..data_ingestion import blend

UTC = timezone.utc
DATA = Path(__file__).resolve().parents[2] / "data" / "local"
MODEL_SHA256 = "158e70065b41b079b4049b9c0ec3989b5da03497cc043453b293c2e3f3ca3e18"
MODELS = ("calendar", "weather")
NOTE = (
    "Experimental likelihood of at least one recorded wildfire discovery in a 20 km square. "
    "A discovery may follow ignition by hours or days. This cannot estimate danger to a building. "
    "Use local authorities for emergency instructions."
)


def utcnow():
    return datetime.now(UTC)


def tile_xy(latitude, longitude):
    if not (31 <= latitude <= 43 and -126 <= longitude <= -113):
        return None, None, None
    xs, ys = transform("EPSG:4326", "EPSG:3310", [longitude], [latitude])
    x, y = xs[0], ys[0]
    return ld.tile_id(x, y), x, y


def cycle_clocks(meta, day, now):
    """The object date is a service timestamp, never a proxy for household receipt."""
    posted, started, received = [datetime.fromisoformat(meta[k]) for k in ("published", "requested", "received")]
    cycle = blend.cycle_at(day)
    if not (
        meta["source"] == blend.url(day)
        and meta["cycle"] == cycle.isoformat()
        and cycle <= posted <= cycle + timedelta(hours=6)
        and cycle <= started <= received <= now
        and posted <= received
    ):
        raise ValueError("Stale, late or inconsistent NBS product")
    return received


class LocalModel:
    def __init__(self):
        raw = (DATA / "ca_nbs.json").read_bytes()
        if blend.digest(raw) != MODEL_SHA256:
            raise ValueError("Local model checksum mismatch")
        model = json.loads(raw)
        tiles = (DATA / "ca_grid.npz").read_bytes()
        if model["grid_sha256"] != blend.digest(tiles):
            raise ValueError("Local geography checksum mismatch")
        if (
            tuple(model["fixed"]) != ld.FIXED
            or tuple(model["weather"]["features"]) != ld.FEATURES
            or tuple(model["calendar"]["features"]) != ld.CALENDAR
        ):
            raise ValueError("Unexpected local model schema")
        with np.load(BytesIO(tiles), allow_pickle=False) as grid:
            self.grid = {k: grid[k] for k in grid.files}
        self.indices = {int(t): i for i, t in enumerate(self.grid["tiles"])}
        self.stations = model["stations"]
        self.covers = model["covers"]
        self.version = model["version"]
        self.hours = np.asarray(model["hours"], dtype=float)
        self.trees = {k: ld.Forest(model[k]) for k in MODELS}
        self.calibration = {k: model[k]["calibration"] for k in MODELS}

    def locate(self, latitude, longitude):
        key, x, y = tile_xy(latitude, longitude)
        i = self.indices.get(key)
        if i is None:
            return None
        west, south = ld.tile_corner(key)
        col = (x - west) / 1000
        row = 20 - (y - south) / 1000
        if self.grid["ranks"][i, 19 - int((y - south) // 1000), int(col)] == 255:
            return None
        return i, col, row

    def context(self, i, col, row):
        g = self.grid
        key = int(g["tiles"][i])
        site = str(g["site"][i])
        return dict(
            tile=key,
            center=g["centers"][i].tolist(),
            side_km=20,
            area_km2=int(g["fixed"][i, 2]),
            station=dict(code=site, **self.stations[site], distance_from_center_km=round(g["distance"][i] / 1000, 2)),
            map=dict(
                orientation="grid north",
                projection="EPSG:3310",
                cell_km=1,
                point=[round(col, 4), round(row, 4)],
                missing=255,
                percentile=g["ranks"][i].tolist(),
                covers=self.covers,
                cover=g["cover"][i].tolist(),
                roads=g["roads"][i].tolist(),
                height_20m=g["terrain"][i].tolist(),
                meaning="Static rank of report concentration among mapped cells in this square. "
                "No timing, ignition or property probabilities.",
            ),
        )

    def predict(self, day: date, records, *, indices=None, later=False, native=True):
        """One row per supported tile. A missing station is an abstention, never a zero."""
        g = self.grid
        eligible = [
            i
            for i in (range(len(self.indices)) if indices is None else indices)
            if g["distance"][i] <= ld.SITE_LIMIT_M and g["site"][i] in records
        ]
        if not eligible:
            return None
        ix = np.asarray(eligible, dtype=int)
        start = 8 if later else 0
        raw = np.stack([records[g["site"][i]][:, start : start + 9] for i in ix])
        dynamic = ld.weather(raw, g["delta"][ix])
        target = day + timedelta(days=int(later))
        calendar = np.repeat(ld.calendar([target]), len(ix), axis=0)
        result = dict(indices=ix, tiles=g["tiles"][ix], dynamic=dynamic, starts=ld.intervals(target))
        for name in MODELS:
            design = ld.design(g["fixed"][ix], calendar, dynamic if name == "weather" else None)
            z = self.trees[name].predict(design, native=native)
            p, rate = ld.probabilities(z, self.calibration[name])
            result[name] = dict(daily=p, three_hour=-np.expm1(-rate), hourly=ld.hourly_probabilities(rate, self.hours))
        return result


@lru_cache(maxsize=1)
def model():
    return LocalModel()


def _union(prob):
    return float(-np.expm1(np.log1p(-prob).sum()))


def _neighbors(m, key):
    for y in (1, 0, -1):
        for x in (-1, 0, 1):
            if 0 <= key % 50 + x < 50:
                idx = m.indices.get(key + 50 * y + x)
                if idx is not None:
                    yield idx, x, y


def rolling(m, i, day, records, now):
    """Show at most 24 full hours ahead. Never count hours that have elapsed."""
    key = int(m.grid["tiles"][i])
    neighbors = list(_neighbors(m, key))
    indices = [idx for idx, _, _ in neighbors]
    start = ld.intervals(day)[0]
    offset = max(0, math.ceil((now - start).total_seconds() / 3600))
    if offset >= 48 or m.grid["site"][i] not in records:
        return None
    duration = min(24, 48 - offset)
    segments = [m.predict(day, records, indices=indices, later=later) for later in range(2 if offset else 1)]
    ix = segments[0]["indices"].tolist()
    focus = ix.index(i)
    a = start + timedelta(hours=offset)
    full = {
        name: np.concatenate([s[name]["hourly"] for s in segments], axis=1)[:, offset : offset + 24] for name in MODELS
    }
    days = {name: [_union(row) for row in p] for name, p in full.items()}
    nearby = []
    for idx, x, y in neighbors:
        n = ix.index(idx) if idx in ix else None
        nearby.append(
            dict(
                tile=int(m.grid["tiles"][idx]),
                east=x,
                north=y,
                center=m.grid["centers"][idx].tolist(),
                **{k: p[n] if n is not None else None for k, p in days.items()},
            )
        )
    hourly = []
    for n in range(duration):
        h = offset + n
        values = segments[h // 24]["dynamic"][focus, (h % 24) // 3]
        features = dict(zip(ld.DYNAMIC, values.tolist()))
        hourly.append(
            dict(
                start=(a + timedelta(hours=n)).isoformat(),
                weather=float(full["weather"][focus, n]),
                calendar=float(full["calendar"][focus, n]),
                guidance_day=1 + h // 24,
                interval_start=(start + timedelta(hours=h // 3 * 3)).isoformat(),
                **{
                    field: round(features[field], 3)
                    for field in ("temp_c", "vpd_kpa", "wind_ms", "gust_ms", "precip_pct", "rain_mm", "thunder_pct")
                },
            )
        )
    return dict(
        start=a.isoformat(),
        end=(a + timedelta(hours=duration)).isoformat(),
        hours=hourly,
        weather=days["weather"][focus],
        calendar=days["calendar"][focus],
        window="partial" if duration < 24 else ("12_utc" if not offset else "rolling"),
        second_day_hours=min(offset, duration),
        nearby=nearby,
        timing="Hourly estimates split each 3-hour intensity using historical reporting patterns. "
        "A rolling window includes second-day guidance and is outside the fixed 12 UTC test.",
        weather_units="3-hour mean wind and gust in m/s, mid-interval temperature in °C and VPD in kPa. "
        "Thunder percent over 3 hours. Rain mm and chance percent over 6 hours repeat across both intervals.",
    )


def outlook(latitude, longitude, *, fetch=True):
    m = model()
    where = m.locate(latitude, longitude)
    common = dict(
        version=m.version,
        model_sha256=MODEL_SHA256,
        notice=NOTE,
        generated_at=utcnow().isoformat(),
        forecast=None,
        notifications=False,
    )
    if not where:
        return dict(common, status="outside_mask", context=None)
    i, col, row = where
    common["context"] = m.context(i, col, row)
    if m.grid["distance"][i] > ld.SITE_LIMIT_M:
        return dict(common, status="distant_station")
    if not fetch:
        return dict(common, status="map_only")
    now = utcnow()
    # Yesterday's second day can provide guidance through +54 h. After 12 UTC,
    # use only an existing local receipt for a shortened display. The forecast
    # ledger never calls this fallback and records no retrospective issues.
    day = now.date()
    choices = [day] if now >= blend.cycle_at(day) else []
    choices.append(day - timedelta(days=1))
    # A product from two dates ago can still have valid hours before 12 UTC.
    if now < ld.intervals(day)[0]:
        choices.append(day - timedelta(days=2))
    status = "source_unavailable"
    for cycle_day in choices:
        try:
            local_only = now >= ld.intervals(cycle_day)[0] + timedelta(days=1)
            reader = blend.saved_cycle if local_only else blend.read_cycle
            meta, records = reader(cycle_day, m.stations)
            now = utcnow()
            cycle_clocks(meta, cycle_day, now)
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, OverflowError):
            continue
        view = rolling(m, i, cycle_day, records, now)
        if view is None:
            status = "missing_station"
            continue
        view["prior_cycle"] = cycle_day < day and now >= blend.cycle_at(day)
        common.update(forecast=view, generated_at=utcnow().isoformat(), source=meta)
        return dict(common, status="available")
    return dict(common, status=status)
