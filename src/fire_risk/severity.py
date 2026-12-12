"""Research probabilities of crossing 100 acres, conditional on a reported wildfire."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from typing import Annotated, Optional

from fastapi import APIRouter, Query, HTTPException

from ..utils.config import config

router = APIRouter(prefix="/severity")


def features(latitude: float, longitude: float, month: int, hour: int) -> list[float]:
    """Discovery information only. Hour uses California local time."""
    season = 2 * math.pi * (month - 1) / 12
    clock = 2 * math.pi * hour / 24
    return [
        (latitude - 37.5) / 2.5,
        (longitude + 120) / 2,
        math.sin(season),
        math.cos(season),
        math.sin(clock),
        math.cos(clock),
    ]


def size_feature(discovery_acres: float) -> float:
    """Dampen the differences between frequently reported tiny starting sizes."""
    return math.log10(1 + discovery_acres / 0.1)


@lru_cache(maxsize=2)
def model(with_size: bool = False):
    try:
        artifact = "discovery_model.json" if with_size else "model.json"
        fit = json.loads((config.data_dir / "severity" / artifact).read_text())
        if not isinstance(fit, dict) or not all(fit.get(key) for key in ("summary", "density", "coef", "bootstrap")):
            raise ValueError("Incomplete final-size model")
        width = 8 if with_size else 7
        if any(len(row) != width for row in [fit["coef"], *fit["bootstrap"]]):
            raise ValueError("Incorrect severity model dimensions")
        if bool(fit["summary"].get("size_used")) != with_size:
            raise ValueError("Severity model does not match the requested outcome")
        return fit
    except (OSError, ValueError, TypeError, AttributeError) as error:
        label = "Fire-out proxy" if with_size else "Final-size"
        raise HTTPException(503, f"{label} model is unavailable.") from error


def probability(x: list[float], coefficients: list[float]) -> float:
    logit = coefficients[0] + sum(a * b for a, b in zip(x, coefficients[1:]))
    return 1 / (1 + math.exp(-logit))


@router.get("/summary")
def summary(with_size: bool = False):
    """Return held-out performance and reporting scope."""
    return (model(True) if with_size else model())["summary"]


@router.get("/outlook")
def outlook(
    latitude: float = Query(..., ge=32, le=42.2),
    longitude: float = Query(..., ge=-125, le=-114),
    month: int = Query(..., ge=1, le=12),
    hour: int = Query(..., ge=0, le=23),
    discovery_acres: Annotated[Optional[float], Query(gt=0, lt=100)] = None,
):
    """Estimate ≥100 acres. Supplying discovery acres selects the distinct fire-out proxy cohort."""
    fit = model(True) if discovery_acres is not None else model()
    # Approximate local sample density from rounded 0.1-degree cells.
    n = sum(
        count
        for lat, lon, count in fit["density"]
        if math.hypot((lat - latitude) * 111.2, (lon - longitude) * 111.2 * math.cos(math.radians(latitude))) <= 50
    )
    if n < 20:
        raise HTTPException(422, "Too few historical size records within 50 km.")
    x = features(latitude, longitude, month, hour)
    if discovery_acres is not None:
        x.append(size_feature(discovery_acres))
    p = probability(x, fit["coef"])
    draws = sorted(probability(x, coef) for coef in fit["bootstrap"])
    result = dict(
        probability=p,
        lower=draws[int(len(draws) * 0.025)],
        upper=draws[int(len(draws) * 0.975)],
        sample_within_50km=n,
        month=month,
        hour=hour,
        latitude=latitude,
        longitude=longitude,
        **fit["summary"],
    )
    if discovery_acres is not None:
        result["discovery_acres"] = discovery_acres
    return result
