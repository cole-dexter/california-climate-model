"""Release policy tests. Passing a retrospective check must leave production defaults untouched."""

import json
from copy import deepcopy
from statistics import fmean

import pytest

from src.api.routes.fire_risk import GridFireSpreadRequest
from src.climate import validation_policy as policy
from src.climate.hazard_validation import hazard_validation
from src.fire_risk.occurrence import get_occurrence_summary


def test_release_report_is_paired_serializable_and_preserves_defaults():
    discovery = deepcopy(get_occurrence_summary())
    weather = deepcopy(hazard_validation())
    snapshots = {
        "calibration": deepcopy(policy.calibration_report()),
        "forecast_skill": deepcopy(policy.forecast_skill()),
        "perimeters": deepcopy(policy.perimeter_report()),
    }
    result = policy.research_results()
    json.dumps(result, allow_nan=False)
    for key, expected in snapshots.items():
        assert result[key] == expected

    wind, rain = result["forecast_skill"]["indicators"]
    assert wind["hit_changes"]["raw"] == {"gained": 15, "lost": 2}
    assert rain["hit_changes"]["raw"] == {"gained": 0, "lost": 1}
    for row in [wind, rain]:
        for key, counts in row["hit_changes"].items():
            assert row["candidate"]["hits"] == row[key]["hits"] + counts["gained"] - counts["lost"]

    report = result["candidate_checks"]
    assert {item["name"]: item["status"] for item in report["candidates"]} == {
        "Discovery calibration": "hold",
        "Terrain spread": "hold",
        "Wind correction": "needs_independent_test",
        "Rain correction": "hold",
    }
    for entry in report["candidates"]:
        assert entry["checks"] and all(type(flag) is bool for flag in entry["checks"].values())
        assert (entry["status"] == "needs_independent_test") == all(entry["checks"].values())
    assert report["candidates"][0]["checks"] == result["calibration"]["gate"]["checks"]
    means = report["per_incident_mean_overlap"]
    assert len(means) == len(result["perimeters"]["events"]) == 2
    for summary, event in zip(means, result["perimeters"]["events"]):
        assert summary["event_id"] == event["event_id"]
        assert summary["maps"] == 3
        for model in ("grid", "terrain", "baseline"):
            scores = [run["iou"] for row in event["observations"] for run in row["runs"] if run["model"] == model]
            assert summary[model] == pytest.approx(fmean(scores))

    # No implicit opt-in, even for the candidate that clears all retrospective checks.
    settings = GridFireSpreadRequest(ignition_latitude=39.7, ignition_longitude=-121.5)
    assert not settings.dynamic_moisture and not settings.terrain_wind and not settings.physical_spotting
    assert get_occurrence_summary() == discovery
    assert hazard_validation() == weather
    assert result["calibration"]["metrics"]["original"]["brier"] == pytest.approx(discovery["metrics"]["brier"])
    result["forecast_skill"]["indicators"].clear()
    assert policy.forecast_skill() == snapshots["forecast_skill"]


def observation(grid, terrain, baseline):
    return {
        "boundary_reached": False,
        "quality_flags": [],
        "runs": [
            {"model": name, "iou": iou, "boundary_reached": False}
            for name, iou in [("terrain", terrain), ("baseline", baseline), ("grid", grid)]
        ],
    }


def test_terrain_requires_paired_unclipped_maps_and_strict_wins_on_every_fire():
    clipped = [observation(0.8, 0.1, 0.9) for _ in range(3)]
    clipped[0]["quality_flags"] = ["possible_domain_clipping"]
    clipped[1]["boundary_reached"] = True
    clipped[2]["runs"][0]["boundary_reached"] = True
    incomplete = observation(0.1, 0.9, None)
    events = [
        {"event_id": "a", "observations": [*clipped, incomplete, observation(0.1, 0.95, 0.2)]},
        {"event_id": "b", "observations": [observation(0.5, 0.5, 0.6)]},
    ]
    study = {"status": "available", "events": events}
    means = policy._incident_means(study)
    assert means[0] == {"event_id": "a", "maps": 1, "grid": 0.1, "terrain": 0.95, "baseline": 0.2}
    assert policy._terrain_checks(means) == {
        "paired_maps_every_fire": True,
        "beats_grid_every_fire": False,
        "beats_radial_every_fire": False,
    }
    events[1]["observations"] = [observation(0.6, 0.8, 0.4), observation(0.7, 0.6, 0.6)]
    assert all(policy._terrain_checks(policy._incident_means(study)).values())
    events[1]["observations"] = clipped
    means = policy._incident_means(study)
    assert means[1]["maps"] == 0 and means[1]["terrain"] is None
    assert not any(policy._terrain_checks(means).values())
    assert not any(policy._terrain_checks([]).values())


@pytest.mark.parametrize("reference", ["raw", "persistence"])
@pytest.mark.parametrize("field,value", [("mae", 1), ("csi_pct", 50), ("csi_pct", None), ("misses", 0), ("n", 99)])
def test_weather_requires_every_check_against_both_references(reference, field, value):
    base = dict(n=100, mae=2, hits=3, misses=1, csi_pct=30)
    candidate = dict(n=100, mae=1, hits=3, misses=1, csi_pct=50)
    row = dict(key="wind", n=100, raw=base.copy(), persistence=base.copy(), candidate=candidate)
    study = dict(status="available", indicators=[row])
    assert all(policy._weather_checks(study, "wind").values())
    row[reference][field] = value
    assert policy._candidate("wind", policy._weather_checks(study, "wind"))["status"] == "hold"


def test_no_hits_and_unavailable_evidence_never_pass(monkeypatch):
    def missing():
        raise FileNotFoundError("missing station archive")

    monkeypatch.setattr(policy, "calibration_report", missing)
    monkeypatch.setattr(policy, "perimeter_report", lambda: {"status": "unavailable", "events": []})
    monkeypatch.setattr(policy, "forecast_skill", lambda: {"status": "unavailable", "indicators": []})
    result = policy.research_results()
    checks = result["candidate_checks"]
    assert result["calibration"]["status"] == "unavailable"
    assert checks["per_incident_mean_overlap"] == []
    assert len(checks["candidates"]) == 4 and all(c["status"] == "hold" for c in checks["candidates"])
    assert policy._candidate("missing", {})["status"] == "hold"

    base = dict(n=50, hits=0, misses=3, mae=1.2, csi_pct=0)
    candidate = dict(base, mae=1.1)
    report = dict(
        status="available", indicators=[dict(key="rain", n=50, candidate=candidate, raw=base, persistence=base)]
    )
    assert not policy._weather_checks(report, "rain")["positive_hits"]
