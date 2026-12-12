"""Coverage, provenance, temporal leakage and numerical parity for the agency replay."""

import csv
import json
from pathlib import Path
from statistics import median

import pytest

from src.climate.models import GeographicPoint
from src.fire_risk.backtest import _spread
from src.fire_risk.report_timing import HOUR, _area, _forcing, _score, _utc, benchmark_weather, report_timing_study
from src.utils.config import config

DATA = Path(config.data_dir)


@pytest.fixture(scope="module")
def study():
    return report_timing_study()


@pytest.fixture()
def corral(study):
    key = "corral_grass_fire_2024"
    cases = json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]
    case = next(c for c in cases if c["id"] == key)
    extra = json.loads((DATA / "report_timing.json").read_text())["cases"][key]
    report = next(r for r in study["reports"] if r["id"] == key and r["report_group"] == "next")
    return case, report.copy(), extra


def test_all_bracketing_records_preserved(study):
    rows = study["reports"]
    by_url = {row["report_url"]: row for row in rows}
    assert len(by_url) == len(rows) == 27
    original = list(csv.DictReader((DATA / "benchmark_timing.csv").read_text().splitlines()))
    assert len(original) == 7
    for record in original:
        for side in ("prior", "next"):
            row = by_url[record[side + "_url"]]
            assert row["reported_acres"] == int(record[side + "_acres"])
            assert row["reported_at"] == record[side + "_time"]
            assert row["incident_start"] == record["cal_fire_start"]
            assert row["archive_acres"] == float(record["archive_acres"])
            assert row["report_group"] == side
            elapsed = (_utc(row["reported_at"]) - _utc(row["incident_start"])) / HOUR
            assert row["elapsed_hours"] == round(elapsed, 4)
            assert row["horizon_offset_hours"] == round(elapsed - int(record["horizon_h"]), 4)
    assert sum(r["report_group"] == "supplemental" for r in rows) == 13
    json.dumps(study, allow_nan=False)


def test_only_covered_updates_score(study):
    summary = study["summary"]
    assert summary["paired_count"] == summary["scored_count"] == 23
    assert summary["excluded_count"] == 4
    assert summary["paired_incident_count"] == 6
    for row in study["reports"]:
        if row["id"] in {"line_fire_2024", "bridge_fire_2024"}:
            for source in ("station", "hrrr"):
                assert row[source + "_acres"] is None
                assert "date" in row[source + "_exclusion"]
        else:
            start = _utc(row["incident_start"])
            end = _utc(row["reported_at"])
            assert _utc(row["hrrr_cycle_time"]) <= _utc(row["hrrr_issue_time"]) <= start
            assert _utc(row["station_first_observed"]) <= start
            assert end - HOUR <= _utc(row["station_last_observed"]) < end
            assert min(row["station_acres"], row["hrrr_acres"]) > 0


@pytest.mark.parametrize("field", ["station", "hrrr"])
def test_scores_use_update_sizes_and_latest_pair(study, field):
    key = field + "_acres"
    scored = [r for r in study["reports"] if r[key] is not None]
    latest = {r["id"]: r for r in sorted(scored, key=lambda x: _utc(x["reported_at"]))}
    for group, rows in (("paired_", scored), ("latest_", list(latest.values()))):
        score = study["metrics"][group + field]
        ratios = [r[key] / r["reported_acres"] for r in rows]
        assert score["n"] == len(rows)
        assert score["incidents"] == 6
        assert score["median_factor_error"] == round(median(max(f, 1 / f) for f in ratios), 2)
        assert score["within_2x_pct"] == round(100 * sum(0.5 <= f <= 2 for f in ratios) / len(rows), 1)
    assert _score([], key)["median_factor_error"] is None


def test_weather_extensions_required_and_no_late_forecast(corral):
    case, report, extra = corral
    for mode in ("forecast", "observed"):
        with pytest.raises(ValueError, match="after final"):
            _forcing(case, report, {**extra, mode: {}}, mode)
    pub = extra["forecast"]["published"]
    pub[next(iter(pub))] = report["reported_at"]
    with pytest.raises(ValueError, match="unavailable at start"):
        _forcing(case, report, extra, "forecast")
    extra["initial"]["sample"]["observed"] = report["reported_at"]
    with pytest.raises(ValueError, match="gap"):
        _forcing(case, report, extra, "observed")


def test_fractional_replay_matches_existing_hourly_solver(corral):
    case, report, _ = corral
    weather, _ = benchmark_weather(case)
    start = _utc(report["incident_start"])
    samples = [(start + i * HOUR, w) for i, w in enumerate(weather)]
    point = GeographicPoint(case["latitude"], case["longitude"], case["elevation_m"])
    assert (
        _area(case, start, start + len(samples) * HOUR, samples)
        == _spread(case, point, weather)["predicted_area_acres"]
    )
    # Each ellipse axis scales linearly within the first constant weather block.
    hour = _area(case, start, start + HOUR, samples[:1])
    assert hour > 0
    assert _area(case, start, start + HOUR / 2, samples[:1]) == pytest.approx(hour / 4, abs=0.1)


def test_publication_hashes_and_repeated_sizes(study):
    seen = {}
    for row in study["reports"]:
        assert len(bytes.fromhex(row["page_sha256"])) == 32
        key = (row["id"], row["reported_acres"])
        when = _utc(row["reported_at"])
        first = seen.setdefault(key, when)
        expected = None if first == when else round((when - first) / HOUR, 4)
        assert row["hours_since_same_size_report"] == expected
    assert study["metrics"]["first_size_hrrr"]["n"] == 16
    assert study["metrics"]["bracket_station"]["n"] == 10


def test_invalid_inputs_are_source_specific(corral):
    case, report, extra = corral
    extra["observed"]["rows"][0]["temperature"] = float("nan")
    with pytest.raises(ValueError, match="Invalid supplementary weather"):
        _forcing(case, report, extra, "observed")
    assert _forcing(case, report, extra, "forecast")
    extra["forecast"]["rows"][0]["valid"] = report["reported_at"]
    with pytest.raises(ValueError, match="misaligned"):
        _forcing(case, report, extra, "forecast")
    report["incident_start"] = (_utc(report["incident_start"]) + HOUR).isoformat()
    with pytest.raises(ValueError, match="Archive start"):
        _forcing(case, report, extra, "observed")
