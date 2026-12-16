"""Read operator-selected observations and forecast files. No filesystem paths from requests."""

import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .landscape import _bounds, _read_file
from .wind_archive import BUCKETS, product_url


def _time(text):
    stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Expected time offset")
    return stamp.astimezone(timezone.utc)


def weather_fields(rows, lat, lon, n, cell, spatial):
    data = []
    for h in rows:
        angle = math.radians(h.wind_direction_deg)
        data.append(
            dict(
                east=-h.wind_speed_ms * math.sin(angle),
                north=-h.wind_speed_ms * math.cos(angle),
                temperature=h.temperature_c,
                humidity=h.humidity_pct,
                rain=h.precipitation_mm_hr,
            )
        )
    if not spatial:
        return data, "Point timeline"
    with np.load(Path(os.environ["CLIMATE_FRONT_DIR"]) / "forecast.npz", allow_pickle=False) as archive:
        if (float(archive["lat"]), float(archive["lon"]), float(archive["cell"])) != (lat, lon, cell):
            raise ValueError("Forecast is for another location or resolution")
        cycle = _time(archive["cycle"])
        start = rows[0].timestamp.astimezone(timezone.utc)
        if cycle.minute or cycle.second or cycle.microsecond or cycle + timedelta(hours=3) > start:
            raise ValueError("Cycle too recent")
        if "format" in archive:
            if str(archive["format"]) != "hrrr-wind-v1":
                raise ValueError("Unknown local wind archive")
            valid = [_time(t) for t in archive["valid"]]
            cutoff = _time(archive["cutoff"])
            if (
                not 1 <= len(valid) <= 12
                or cutoff > start
                or any(archive[k].shape != (len(valid),) for k in ("published", "source", "sha256"))
            ):
                raise ValueError("Invalid wind timeline")
            east, north = archive["east"], archive["north"]
            if not all(
                a.shape == (len(valid), n, n) and np.isfinite(a).all() and (abs(a) <= 150).all() for a in (east, north)
            ):
                raise ValueError("Wind field mismatch")
            first = cutoff.replace(minute=0, second=0, microsecond=0)
            sources = archive["source"]
            times = archive["published"]
            digests = archive["sha256"]
            for i, t in enumerate(valid):
                lead = int((t - cycle).total_seconds() / 3600)
                if (
                    t != first + timedelta(hours=i)
                    or not cycle <= _time(times[i]) <= cutoff
                    or not cycle + timedelta(hours=1) <= t <= cycle + timedelta(hours=48)
                    or not re.fullmatch(r"[0-9a-f]{64}", str(digests[i]))
                    or str(sources[i]) not in {product_url(cycle, lead, b) for b in BUCKETS}
                ):
                    raise ValueError("Wind archive date or provenance mismatch")
            for record, h in zip(data, rows):
                stamp = h.timestamp.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
                i = valid.index(stamp)
                record.update(east=east[i], north=north[i])
            return data, "HRRR wind " + cycle.isoformat() + " with point temperature, humidity and precipitation"
        for key in ("east", "north", "temperature", "humidity"):
            a = archive[key]
            if a.ndim != 3 or a.shape[1:] != (n, n):
                raise ValueError("Forecast grid mismatch")
            for record, h in zip(data, rows):
                i = int((h.timestamp - cycle).total_seconds() // 3600) - 1
                if not 0 <= i < len(a):
                    raise ValueError("Outside forecast hours")
                record[key] = a[i]
    return data, "HRRR " + cycle.isoformat() + " with point precipitation"


def surfaces(lat, lon, n, cell, start):
    folder = Path(os.environ["CLIMATE_FRONT_DIR"])
    meta = json.loads((folder / "surfaces.json").read_text())
    options = {}
    ages = {}
    for key, days in [("dead", 1), ("live", 30), ("stress", 30), ("barriers", 3650), ("urban", 3650)]:
        if key not in meta:
            continue
        age = start - _time(meta[key])
        if not timedelta() <= age <= timedelta(days=days):
            raise ValueError("Outdated or future surface")
        values = _read_file(
            str(folder / (key + ".tif")), _bounds(lat, lon, cell, n), n, key not in ("barriers", "urban")
        )
        if not np.isfinite(values).all():
            raise ValueError("Missing grid coverage")
        if key in ("barriers", "urban") and not np.isin(values, [0, 1]).all():
            raise ValueError("Expected binary mask")
        options[key] = values
        ages[key] = round(age.total_seconds() / 3600, 2)
    if not options:
        raise ValueError("No registered surfaces")
    return options, ages
