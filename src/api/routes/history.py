"""County climate summaries from an offline snapshot of public observations and reanalysis."""

import json
import math
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ...utils.config import config

router = APIRouter()
METRICS = ("temperature_c", "precipitation_mm", "high_vpd_days")


def _summarize(record, first, last):
    """Ordinary least-squares slopes for consecutive, complete calendar years."""
    years = range(first, last + 1)
    values = record["annual"]
    if first != 1991 or last < 2020 or len(values) != len(years):
        raise ValueError("Missing years in the historical archive")
    if any(len(row) != 3 or not all(map(math.isfinite, row)) for row in values):
        raise ValueError("Missing measurements in the historical archive")
    origin = mean(years)
    denominator = sum((year - origin) ** 2 for year in years)
    normals = {}
    trends = {}
    for key, series in zip(METRICS, zip(*values)):
        normals[key] = round(mean(series[:30]), 3)
        numerator = sum((year - origin) * value for year, value in zip(years, series))
        trends[key] = round(10 * numerator / denominator, 3)

    annual = []
    for year, row in zip(years, values):
        readings = dict(zip(METRICS, row))
        annual.append(
            {
                "year": year,
                **readings,
                "anomaly": {key: round(value - normals[key], 3) for key, value in readings.items()},
            }
        )
    return {**record, "annual": annual, "normal": normals, "trend_per_decade": trends}


@lru_cache(maxsize=1)
def _archive(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    counties = [_summarize(c, raw["first_year"], raw["last_year"]) for c in raw["counties"]]
    by_fips = {county["fips"]: county for county in counties}
    if len(counties) != 58 or set(by_fips) != {f"06{n:03d}" for n in range(1, 116, 2)}:
        raise ValueError("Incomplete California county archive")
    for county in counties:
        reference = by_fips[county["reference"]]
        if reference["climate_division"] != county["climate_division"] or reference["era5_cell"] != county["era5_cell"]:
            raise ValueError("Invalid county reference cell")
    return {
        **raw,
        "baseline": [1991, 2020],
        "sources": {
            "temperature_c": "NOAA nClimDiv county mean of monthly average temperatures",
            "precipitation_mm": "NOAA nClimDiv county sum of monthly precipitation",
            "high_vpd_days": "Annual days reaching 3 kPa VPD at one ERA5 cell via Open-Meteo",
            "rings": "U.S. Census Bureau, 2024 cartographic boundaries, simplified for display",
        },
        "counties": counties,
    }


@router.get("/counties")
def get_county_history(fips: Optional[str] = Query(None, pattern=r"^06[0-9]{3}$")):
    """Annual values, anomalies from 1991–2020 and trends for one or all CA counties.

    VPD represents drying conditions at a reference grid cell. It cannot indicate
    the number of warnings, fires or days of fire danger in a county.
    """
    try:
        archive = _archive(config.data_dir / "county_history.json")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(503, "County history archive unavailable or incomplete") from exc
    if fips is None:
        return archive
    counties = [county for county in archive["counties"] if county["fips"] == fips]
    if not counties:
        raise HTTPException(404, "Unknown California county FIPS code")
    return {**archive, "counties": counties}
