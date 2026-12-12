"""Reproducible forecast verification and exclusion checks, with no network or database."""

import csv
import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.climate import hazard_validation as validation


def test_scores_count_both_classes_and_compare_additive_errors():
    samples = [(10, 10, 0), (12, 9, 0), (1, 11, 0), (3, 1, 0)]
    score = validation._scores(samples, 10, 0)
    assert [score[k] for k in ("hits", "misses", "false_alarms", "correct_negatives")] == [1, 1, 1, 1]
    assert score["mae"] == 3.75 and score["bias"] == -1.25
    assert score["recall_pct"] == score["precision_pct"] == 50
    assert score["csi_pct"] == 33.33
    baseline = validation._scores(samples, 10, 2)
    assert baseline["precision_pct"] is None and baseline["recall_pct"] == 0
    empty = validation._scores([], 10, 0)
    assert empty["mae"] is None and empty["csi_pct"] is None and empty["n"] == 0


def test_windows_never_bridge_gaps_or_count_a_night_twice():
    start = datetime(2024, 7, 8, 5, tzinfo=timezone.utc)
    rows = {}
    for hour in range(9):
        metric = dict(heat=25, rain=4, wind=0, fosberg_ffwi=2, temp=25 + hour)
        rows["TEST", start + hour * validation.HOUR] = ((metric, metric, metric), hour == 4, False)
    full = validation._samples(rows)
    assert full["overnight_heat"] == [(25, 25, 25)]
    assert full["rain_3h"] == [(12, 12, 12)] * 7
    clean = validation._samples(rows, exclude_flagged=True)
    assert not clean["overnight_heat"] and len(clean["rain_3h"]) == 4


def test_bundled_panel_includes_controls_and_scores_the_same_pairs():
    report = validation.hazard_validation()
    assert report["status"] == "available"
    assert report["lead_hours"] == [5, 24]
    assert report["event_count"] == len(report["events"])
    assert report["possible_hours"] == report["event_count"] * report["station_count"] * 20
    assert report["matched_hours"] == sum(e["matched_hours"] for e in report["events"])
    assert 0.95 * report["possible_hours"] < report["matched_hours"] <= report["possible_hours"]
    assert 0 < report["flagged_pairs"] < report["matched_hours"]
    cycles = {validation._utc(e["cycle"]) for e in report["events"]}
    for event in report["events"]:
        if not event["label"].endswith("+ 7 days"):
            assert validation._utc(event["cycle"]) + 168 * validation.HOUR in cycles
        assert validation._utc(event["latest_publication"]) <= validation._utc(event["cutoff"])
    for indicator in report["indicators"]:
        assert indicator["n"] > 0 and indicator["misses"] > 0 and indicator["correct_negatives"] > 0
        n = indicator["n"]
        for score in (indicator, indicator["persistence"]):
            assert n == score["n"] == sum(score[k] for k in ("hits", "misses", "false_alarms", "correct_negatives"))
        assert (
            indicator["hits"] + indicator["misses"]
            == indicator["persistence"]["hits"] + indicator["persistence"]["misses"]
        )
    primary = report["indicators"][0]
    assert primary["n"] == report["matched_hours"]
    assert report["without_maintenance_flags"][0]["n"] == primary["n"] - report["flagged_pairs"]


@pytest.mark.parametrize("fault", ("checksum", "late", "analysis", "previous", "timing", "duplicate", "distance"))
def test_invalid_source_data_is_rejected(fault):
    folder = Path(__file__).resolve().parents[1] / "data" / "hazards"
    data = gzip.decompress((folder / "forecast_pairs.csv.gz").read_bytes())
    lines = data.decode().splitlines()
    header = next(csv.reader(lines))
    case = next(csv.reader(lines[1:2]))
    manifest = json.loads((folder / "forecast_events.json").read_text())
    meta = manifest["events"][0]
    manifest["events"] = [meta]
    if fault == "late":
        meta["published"]["5"] = "2030-01-01T00:00:00+00:00"
    elif fault == "analysis":
        meta["forecast"] = meta["forecast"].replace("_fcst", "_anl")
    elif fault == "distance":
        meta["grid"][case[header.index("station")]][3] = 35
    elif fault == "previous":
        case[header.index("previous")] = case[header.index("observed")]
    elif fault == "timing":
        case[header.index("lead")] = "21"
    raw = (lines[0] + "\n" + (",".join(case) + "\n") * (2 if fault == "duplicate" else 1)).encode()
    if fault != "checksum":
        manifest["sha256"] = hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError):
        validation._read_panel(manifest, raw)


def test_missing_archive_is_not_zero_error(monkeypatch, tmp_path):
    monkeypatch.setattr(validation.config, "data_dir", str(tmp_path))
    report = validation.hazard_validation()
    assert report["status"] == "unavailable" and not report["indicators"]
