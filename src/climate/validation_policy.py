"""Read-only release checks on paired retrospective studies. No model selection side effects."""

from __future__ import annotations

import math
import zlib
from copy import deepcopy
from statistics import fmean
from zipfile import BadZipFile

from ..fire_risk.calibration import calibration_report
from ..fire_risk.perimeter_validation import perimeter_report
from .hazard_skill import forecast_skill

POLICY = (
    "Retrospective checks can nominate a candidate for independent testing only. "
    "Missing evidence holds the candidate. No result changes the default forecasts or spread settings."
)
MODELS = ("grid", "terrain", "baseline")


def _study(load):
    """An unavailable archive must not suppress the other independent studies."""
    try:
        return deepcopy(load())
    except (OSError, EOFError, KeyError, TypeError, ValueError, IndexError, OverflowError, BadZipFile, zlib.error):
        return {"status": "unavailable", "limitations": ["Missing or invalid validation archive."]}


def _candidate(name: str, checks: dict) -> dict:
    checks = checks or {"available": False}
    return {
        "name": name,
        "checks": checks,
        "status": "needs_independent_test" if all(checks.values()) else "hold",
    }


def _incident_means(study):
    """Compare the same maps for all three models, weighting each map once within a fire."""
    if study.get("status") != "available":
        return []
    means = []
    for event in study["events"]:
        paired = []
        for observation in event["observations"]:
            runs = observation["runs"]
            if (
                observation["boundary_reached"]
                or "possible_domain_clipping" in observation["quality_flags"]
                or any(r["boundary_reached"] for r in runs)
            ):
                continue
            scores = {r["model"]: r["iou"] for r in runs if r["model"] in MODELS}
            if all(scores.get(model) is not None and 0 <= scores[model] <= 1 for model in MODELS):
                paired.append(scores)
        means.append(
            {
                "event_id": event["event_id"],
                "maps": len(paired),
                **{model: fmean(r[model] for r in paired) if paired else None for model in MODELS},
            }
        )
    return means


def _terrain_checks(means):
    complete = bool(means) and all(row["maps"] > 0 for row in means)
    return {
        "paired_maps_every_fire": complete,
        "beats_grid_every_fire": complete and all(row["terrain"] > row["grid"] for row in means),
        "beats_radial_every_fire": complete and all(row["terrain"] > row["baseline"] for row in means),
    }


def _weather_checks(study, key):
    """Both weather references must be beaten on the same hours and at the same threshold."""
    if study.get("status") != "available":
        return {}
    row = next((item for item in study["indicators"] if item["key"] == key), None)
    if not row or not row["n"]:
        return {}
    adjusted = row["candidate"]
    checks = {"positive_hits": adjusted["hits"] > 0}
    for label in ("raw", "persistence"):
        other = row[label]
        if adjusted["n"] != other["n"] or adjusted["n"] != row["n"]:
            return {}
        for field in ("mae", "csi_pct"):
            a, b = adjusted[field], other[field]
            defined = a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
            checks[f"{field}_beats_{label}"] = defined and (a < b if field == "mae" else a > b)
        checks[f"no_more_total_misses_than_{label}"] = adjusted["misses"] <= other["misses"]
    return checks


def research_results() -> dict:
    """Historical studies with separate, explicitly non-promoting candidate assessments."""
    calibration = _study(calibration_report)
    weather = _study(forecast_skill)
    perimeters = _study(perimeter_report)
    means = _incident_means(perimeters)
    discovery = calibration.get("gate", {}).get("checks", {}) if calibration.get("status") != "unavailable" else {}
    candidates = [
        _candidate("Discovery calibration", discovery),
        _candidate("Terrain spread", _terrain_checks(means)),
        _candidate("Wind correction", _weather_checks(weather, "wind")),
        _candidate("Rain correction", _weather_checks(weather, "rain")),
    ]
    return {
        "calibration": calibration,
        "forecast_skill": weather,
        "perimeters": perimeters,
        "candidate_checks": {
            "per_incident_mean_overlap": means,
            "candidates": candidates,
            "policy": POLICY,
        },
    }
