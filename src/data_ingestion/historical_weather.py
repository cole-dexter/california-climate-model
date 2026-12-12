"""Offline, timestamp-checked weather forcings for the fixed wildfire benchmarks."""

import json
import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from ..climate.models import AtmosphericConditions
from ..utils.config import config

PACIFIC = ZoneInfo("America/Los_Angeles")
HOUR = timedelta(hours=1)
SOURCES = {"observed": "IEM ASOS/AWOS routine METAR", "forecast": "NOAA HRRR via Utah HRRR-Zarr"}


def _utc(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Missing time-zone offset")
    return dt.astimezone(timezone.utc)


@lru_cache(maxsize=4)
def _cases(path: Path, modified_ns: int):
    """Re-read a refreshed archive without reparsing it for every benchmark."""
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def benchmark_weather(
    bm: dict,
    mode: str = "observed",
    *,
    hours: Optional[int] = None,
) -> tuple[list[AtmosphericConditions], dict[str, Any]]:
    """Return an intact hourly series or an explicit exclusion. Never substitute a profile."""
    if mode not in SOURCES:
        raise ValueError("Expected observed or forecast")
    n = int(bm["run_hours"]) if hours is None else hours
    if not isinstance(n, int) or not 1 <= n <= int(bm["run_hours"]):
        raise ValueError("Invalid weather horizon")
    meta = dict(
        status="unavailable",
        source=SOURCES[mode],
        station=None,
        distance_km=None,
        start_time=None,
        timing="date_only",
        issue_time=None,
        valid_times=[],
        reason=None,
    )
    try:
        path = Path(config.data_dir) / "historical_weather" / (mode + ".json")
        item = _cases(path, path.stat().st_mtime_ns).get(bm["id"])
        if not item:
            raise ValueError("No archived weather for this case")
        meta.update(item["metadata"])
        if item.get("error"):
            raise ValueError(item["error"])
        start = _utc(meta["start_time"])
        if (
            meta["source"] != SOURCES[mode]
            or meta["timing"] not in {"date_only", "documented"}
            or start.astimezone(PACIFIC).date().isoformat() != bm["date"]
            or meta["site"] != [bm["latitude"], bm["longitude"]]
        ):
            raise ValueError("Benchmark and weather archive do not match")
        if mode == "observed" and (not meta["station"] or not 0 <= meta["distance_km"] <= 80):
            raise ValueError("Invalid weather station or distance")
        if mode == "forecast":
            cycle = _utc(meta["cycle_time"])
            if meta["timing"] != "documented" or not cycle <= _utc(meta["issue_time"]) <= start:
                raise ValueError("No forecast demonstrably available before the recorded start")
            if not meta["published"] or max(map(_utc, meta["published"].values())) != _utc(meta["issue_time"]):
                raise ValueError("Unverified forecast publication time")
        rows = item["rows"][:n]
        if len(rows) != n:
            raise ValueError("Incomplete weather horizon")
        weather, valid = [], []
        for i, row in enumerate(rows, 1):
            stamp = start.replace(minute=0, second=0, microsecond=0) + i * HOUR
            if _utc(row["valid"]) != stamp:
                raise ValueError("Missing or misaligned weather hour")
            if mode == "forecast":
                lead, remainder = divmod(stamp - cycle, HOUR)
                if (
                    remainder
                    or lead < 1
                    or str(lead) not in meta["published"]
                    or _utc(meta["published"][str(lead)]) < cycle
                ):
                    raise ValueError("Missing or invalid HRRR publication record")
            if mode == "observed" and abs(_utc(row["observed"]) - stamp) > timedelta(minutes=20):
                raise ValueError("Station observation outside matching window")
            fields = ("temperature", "humidity", "wind_speed", "wind_direction", "precipitation")
            values = [row[k] for k in fields]
            bounds = [(-80, 65), (0, 100), (0, 125), (0, 360), (0, 500)]
            if not all(math.isfinite(v) and lo <= v <= hi for v, (lo, hi) in zip(values, bounds)):
                raise ValueError("Invalid archived measurement")
            # These four fields have no common station/forecast measurement here.
            # They are neutral placeholders for the AtmosphericConditions schema.
            weather.append(
                AtmosphericConditions(
                    **dict(zip(fields, values)), pressure=1013.25, cloud_cover=0, visibility=18, uv_index=0
                )
            )
            valid.append(stamp.astimezone(PACIFIC).isoformat())
        if mode == "observed":
            meta["observation_times"] = [row["observed"] for row in rows]
            meta["quality_flags"] = sorted({flag for row in rows for flag in row["flags"]})
            if meta["distance_km"] > 30:
                meta["quality_flags"].append("distant_station")
            if abs(meta["station_elevation_m"] - bm["elevation_m"]) > 500:
                meta["quality_flags"].append("elevation_mismatch")
        return weather, {**meta, "status": "available", "valid_times": valid}
    except (OSError, AttributeError, TypeError, KeyError, ValueError, OverflowError) as err:
        return [], {**meta, "status": "unavailable", "reason": str(err), "valid_times": []}
