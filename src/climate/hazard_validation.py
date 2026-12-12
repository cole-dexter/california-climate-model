"""Offline verification of weather thresholds on issued NOAA HRRR forecasts."""

import csv
import gzip
import hashlib
import json
import zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from ..utils.config import config
from .hazards import PACIFIC, _night, _window
from .statewide import _layers, _reference

HOUR = timedelta(hours=1)
SOURCE = "NOAA HRRR operational forecasts via University of Utah HRRR-Zarr"
OBSERVED = "Iowa Environmental Mesonet routine airport reports (ASOS)"
# One decision per sampling unit. The rain checks are the one- and three-hour
# liquid input screens only. No damage, flood, or fire outcome is inferred.
INDICATORS = {
    "heat": ("Heat exposure", "°C", 38),
    "rain": ("Hourly precipitation", "mm/h", 12.7),
    "rain_3h": ("Three-hour precipitation", "mm", 25.4),
    "wind": ("Sustained wind", "m/s", 9),
    "fosberg_ffwi": ("Fosberg FFWI", "FFWI", 40),
    "overnight_heat": ("Overnight minimum", "°C", 24),
}
LIMITS = [
    "Station weather thresholds only. These scores cannot establish flood, ignition, damage or health outcomes.",
    "Selected California episodes and windows seven days later. Adjacent hours and nearby stations are correlated.",
    "These scores verify archived NOAA HRRR runs. They do not test the live Open-Meteo feed or synthetic scenarios.",
    "The initial sample had few heavy-rain readings. More storm dates and coastal stations were added to study rare events.",
    "Hourly totals can differ by up to 15 minutes at station reporting boundaries. Airport exposure differs from terrain.",
    "Three-hour totals need consecutive pairs. Overnight minima count each complete 22:00–06:00 Pacific night once.",
]


def _percent(numerator, denominator):
    return round(100 * numerator / denominator, 2) if denominator else None


def _scores(rows, threshold, column):
    """Columns are forecast, observation, then previous-day observation."""
    hits = misses = false_alarms = correct_negatives = 0
    absolute = bias = 0.0
    for row in rows:
        estimate, observed = row[column], row[1]
        bias += estimate - observed
        absolute += abs(estimate - observed)
        if observed >= threshold:
            if estimate >= threshold:
                hits += 1
            else:
                misses += 1
        elif estimate >= threshold:
            false_alarms += 1
        else:
            correct_negatives += 1
    n = len(rows)
    return {
        "n": n,
        "hits": hits,
        "misses": misses,
        "false_alarms": false_alarms,
        "correct_negatives": correct_negatives,
        "mae": round(absolute / n, 4) if n else None,
        "bias": round(bias / n, 4) if n else None,
        "precision_pct": _percent(hits, hits + false_alarms),
        "recall_pct": _percent(hits, hits + misses),
        "csi_pct": _percent(hits, hits + misses + false_alarms),
    }


def _summary(groups):
    output = []
    for key, (label, unit, threshold) in INDICATORS.items():
        rows = groups[key]
        score = _scores(rows, threshold, 0)
        baseline = _scores(rows, threshold, 2)
        output.append(
            {
                "key": key,
                "label": label,
                "threshold": threshold,
                "unit": unit,
                **score,
                "persistence": baseline,
            }
        )
    return output


def _utc(stamp):
    dt = datetime.fromisoformat(stamp)
    if dt.tzinfo is None:
        raise ValueError("Missing UTC offset")
    return dt.astimezone(timezone.utc)


def _values(row, source):
    temp, rh, wind, rain = (float(row[source + "_" + key]) for key in ("temp", "rh", "wind", "rain"))
    screens = _reference((temp, rh, wind))
    if screens is None or not 0 <= rain <= 500:
        raise ValueError("Out-of-range weather sample")
    # The exact display precision and formulas used for statewide hazard layers.
    metrics = _layers(screens)
    return {
        "heat": metrics["heat_exposure_c"],
        "fosberg_ffwi": metrics["fosberg_ffwi"],
        "wind": wind,
        "rain": rain,
        "temp": temp,
    }


def _read_panel(manifest, data):
    if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
        raise ValueError("Weather verification archive checksum mismatch")
    events = {e["cycle"]: e for e in manifest["events"]}
    stations = set(manifest["stations"])
    leads = manifest["leads"]
    if len(events) != len(manifest["events"]) or not events or leads != list(range(5, 25)) or not stations:
        raise ValueError("Unexpected verification panel")
    for key, meta in events.items():
        cycle = _utc(key)
        cutoff = _utc(meta["cutoff"])
        if cutoff != cycle + 3 * HOUR or not all(
            cycle <= _utc(meta["published"][str(lead)]) <= cutoff for lead in leads
        ):
            raise ValueError("Unverified publication cutoff")
        if meta["forecast"] != f"https://hrrrzarr.s3.amazonaws.com/sfc/{cycle:%Y%m%d}/{cycle:%Y%m%d_%H}z_fcst.zarr/":
            raise ValueError("Expected archived forecasts for this cycle")
    grouped = defaultdict(dict)
    for row in csv.DictReader(data.decode().splitlines()):
        key, site, lead = row["cycle"], row["station"], int(row["lead"])
        meta = events[key]
        stamp = _utc(row["valid"])
        if (
            site not in stations
            or site not in meta["sites"]
            or lead not in leads
            or not 0 <= meta["grid"][site][3] <= 2.15
            or stamp != _utc(key) + lead * HOUR
        ):
            raise ValueError("Unmatched station, grid cell or forecast lead")
        current = _utc(row["observed"])
        previous = _utc(row["previous"])
        if (
            abs(current - stamp) > HOUR / 4
            or abs(previous - (stamp - 24 * HOUR)) > HOUR / 4
            or not previous <= _utc(meta["cutoff"]) < current - HOUR
        ):
            raise ValueError("Observation outside matching window")
        samples = grouped[key]
        if (site, stamp) in samples:
            raise ValueError("Duplicate station hour")
        samples[site, stamp] = (
            tuple(_values(row, kind) for kind in ("forecast", "observed", "previous")),
            row["maintenance"] == "1" or row["prior_maintenance"] == "1",
            row["trace"] == "1",
        )
    if set(grouped) != set(events):
        raise ValueError("Missing verification cycle")
    return grouped


def _samples(observations, exclude_flagged=False):
    """Build separate windows within station, cycle and method, never across gaps."""
    series = defaultdict(dict)
    for (station, stamp), (triplet, flagged, _) in observations.items():
        if not (exclude_flagged and flagged):
            series[station][stamp] = triplet
    samples = defaultdict(list)
    for site in series.values():
        temperatures = [{stamp.timestamp(): rows[i]["temp"] for stamp, rows in site.items()} for i in range(3)]
        for stamp, triplet in site.items():
            for key in ("heat", "rain", "wind", "fosberg_ffwi"):
                samples[key].append(tuple(row[key] for row in triplet))
            past = [site.get(stamp - offset * HOUR) for offset in range(3)]
            if None not in past:
                samples["rain_3h"].append(
                    tuple(round(_window([item[i]["rain"] for item in past], 3), 6) for i in range(3))
                )
            local = stamp.astimezone(PACIFIC)
            if local.hour == 6:
                minima = tuple(_night(local, temps)["value"] for temps in temperatures)
                if None not in minima:
                    samples["overnight_heat"].append(minima)
    return samples


@lru_cache(maxsize=2)
def _report(folder: Path, metadata_time: int, data_time: int):
    """Read a refreshed archive on the next request without network activity."""
    manifest = json.loads((folder / "forecast_events.json").read_text())
    data = gzip.decompress((folder / "forecast_pairs.csv.gz").read_bytes())
    grouped = _read_panel(manifest, data)
    pooled, clean = defaultdict(list), defaultdict(list)
    events = []
    possible = len(manifest["stations"]) * len(manifest["leads"])
    matched_stations = set()
    maintenance = traces = 0
    for meta in sorted(manifest["events"], key=lambda e: e["cycle"]):
        cycle = meta["cycle"]
        observations = grouped[cycle]
        samples = _samples(observations)
        sensitivity = _samples(observations, exclude_flagged=True)
        for key in INDICATORS:
            pooled[key].extend(samples[key])
            clean[key].extend(sensitivity[key])
        sites = {site for site, _ in observations}
        matched_stations.update(sites)
        maintenance += sum(flagged for _, flagged, _ in observations.values())
        traces += sum(trace for _, _, trace in observations.values())
        events.append(
            {
                "id": _utc(cycle).strftime("hrrr_%Y%m%d_%H"),
                "label": meta["label"],
                "cycle": cycle,
                "cutoff": meta["cutoff"],
                "latest_publication": max(meta["published"].values()),
                "station_count": len(sites),
                "stations": sorted(sites),
                "possible_hours": possible,
                "matched_hours": len(observations),
                "indicators": _summary(samples),
                "forecast_url": meta["forecast"],
                "observation_url": meta["observations"],
            }
        )
    return {
        "status": "available",
        "source": SOURCE,
        "observation_source": OBSERVED,
        "event_count": len(events),
        "station_count": len(matched_stations),
        "possible_hours": possible * len(events),
        "matched_hours": len(pooled["heat"]),
        "lead_hours": [min(manifest["leads"]), max(manifest["leads"])],
        "indicators": _summary(pooled),
        "events": events,
        "limitations": LIMITS,
        "baseline": "Previous day's observation at the same UTC hour. Its observation time predates the cutoff.",
        "flagged_pairs": maintenance,
        "trace_hours": traces,
        "without_maintenance_flags": _summary(clean),
    }


def hazard_validation() -> dict:
    """Return the offline study with explicit unavailability on missing or invalid evidence."""
    try:
        folder = Path(config.data_dir) / "hazards"
        return _report(
            folder,
            (folder / "forecast_events.json").stat().st_mtime_ns,
            (folder / "forecast_pairs.csv.gz").stat().st_mtime_ns,
        )
    except (OSError, EOFError, zlib.error, csv.Error, KeyError, TypeError, ValueError, IndexError, OverflowError):
        return {
            "status": "unavailable",
            "source": SOURCE,
            "observation_source": OBSERVED,
            "event_count": 0,
            "station_count": 0,
            "possible_hours": 0,
            "matched_hours": 0,
            "lead_hours": [5, 24],
            "indicators": [],
            "events": [],
            "limitations": ["The verification archive is missing or failed integrity checks."],
        }
