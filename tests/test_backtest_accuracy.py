"""Historical scorekeeping and time separation, independent of fitted accuracy targets."""

from datetime import datetime, timedelta
import json
import math
from statistics import median

import pytest

from src.fire_risk import backtest


@pytest.fixture(scope="module")
def report():
    return backtest.run_california_wildfire_backtest()


def test_independent_score_slices_and_legacy_snapshot(report):
    json.dumps(report, allow_nan=False)
    cases = report["benchmarks"]
    assert len(cases) == len({r["id"] for r in cases})
    fires = [r for r in cases if not r["is_control"]]
    controls = [r for r in cases if r["is_control"]]
    assert len(fires) == 30 and len(controls) == 2
    for key, rows in (("summary", cases), ("fire_summary", fires), ("control_summary", controls)):
        stats = report[key]
        assert stats["total_fires_tested"] == len(rows)
        errors = [math.log10(r["predicted_acres"] / r["observed_acres"]) for r in rows]
        assert stats["median_factor_error"] == pytest.approx(median(10 ** abs(e) for e in errors), abs=0.0051)
        assert stats["geometric_ratio"] == pytest.approx(10 ** (sum(errors) / len(errors)), abs=0.000051)
        hits = sum(r["predicted_risk_level"] == r["expected_risk_level"] for r in rows)
        assert stats["risk_level_accuracy_pct"] == round(100 * hits / len(rows), 1)
    assert report["control_summary"]["r2_log10_acres"] is None
    assert sum(map(sum, report["fire_risk_confusion_matrix"]["counts"])) == len(fires)
    # These are frozen v2.4 predictions and do not constrain the new model.
    assert report["legacy_v24"]["version"].startswith("d289284")
    assert report["legacy_v24"]["fire_summary"]["over_count"] == 29
    assert all(r["v24_acres"] > 0 for r in cases)
    assert report["profile_fire_summary"]["total_fires_tested"] == len(fires)


def test_agency_updates_flag_conflicts_without_replacing_targets(report):
    targets = report["target_counts"]
    assert targets == {"date_mismatch": 2, "acreage_conflict": 4, "bracketed": 1, "unverified": 23, "control": 2}
    for row in report["benchmarks"]:
        audit = row["timing_audit"]
        if audit is None:
            assert row["target_status"] in {"control", "unverified"}
            continue
        start = datetime.fromisoformat(audit["cal_fire_start"])
        nominal = start + timedelta(hours=row["run_hours"])
        assert nominal == datetime.fromisoformat(audit["nominal_end"])
        assert datetime.fromisoformat(audit["prior_time"]) <= nominal <= datetime.fromisoformat(audit["next_time"])
        if row["target_status"] == "date_mismatch":
            assert start.date().isoformat() != row["date"]
        if row["target_status"] == "acreage_conflict":
            assert row["observed_acres"] > max(audit["prior_acres"], audit["next_acres"])


def test_weather_inputs_are_paired_only_on_complete_matching_windows(report):
    rows = report["benchmarks"]
    observed = [r for r in rows if r["weather_source"] == "observed"]
    forecast = [r for r in observed if r["forecast_acres"] is not None]
    assert len(observed) == 30 and len(forecast) == 6
    assert all(r["is_control"] for r in rows if r["weather_source"] == "profile")
    assert report["weather_counts"]["observed"] == len(observed)
    comparison = report["weather_comparison"]
    assert comparison["observed"]["total_fires_tested"] == len(observed)
    assert comparison["same_cases_profile"]["total_fires_tested"] == len(observed)
    assert (
        comparison["forecast"]["total_fires_tested"]
        == comparison["same_cases_observed"]["total_fires_tested"]
        == len(forecast)
    )
    assert comparison["documented_start_count"] + comparison["date_only"]["total_fires_tested"] == len(observed)
    for row in observed:
        assert len(row["weather"]["valid_times"]) == row["run_hours"]
    for row in forecast:
        weather = row["forecast_weather"]
        assert weather["timing"] == "documented"
        assert weather["valid_times"] == row["weather"]["valid_times"]
        assert datetime.fromisoformat(weather["issue_time"]) <= datetime.fromisoformat(weather["start_time"])
    for row in rows:
        if row["weather_source"] == "profile":
            assert row["predicted_acres"] == row["profile_acres"]
            assert row["weather"]["status"] == "unavailable"


def test_rolling_calibration_never_sees_same_year_future_or_conflicting_targets():
    def example(year, target, status="unverified"):
        return dict(
            date=f"{year}-01-01",
            predicted_acres=10,
            observed_acres=target,
            run_hours=12,
            target_status=status,
            weather_source="observed",
        )

    prior = [example(year, size) for year, size in zip(range(2010, 2019), range(10, 100, 10))]
    target = example(2020, 50)
    other = example(2020, 1000)
    future = example(2021, 600)
    synthetic = {**example(2017, 9000), "weather_source": "profile"}
    rows = [target, other, future, synthetic, example(2019, 9000, "acreage_conflict"), *prior]
    result = backtest._prior_year_comparison(rows)
    first = target["calibration"]
    assert first["last_training_year"] == 2018 and first["training_count"] == 9
    assert first["adjusted_acres"] == 50
    assert (first["lower_acres"], first["upper_acres"]) == (10, 90)
    assert first["covered"] and not other["calibration"]["covered"]
    assert result["evaluation_count"] == result["interval_count"] == 3
    assert result["coverage_pct"] == 66.7
    other["observed_acres"] = future["observed_acres"] = 1
    backtest._prior_year_comparison(rows[::-1])
    assert target["calibration"] == first
    small = backtest._prior_year_comparison([target, *prior[:-1]])
    assert small["interval_count"] == 0 and small["coverage_pct"] is None
    assert target["calibration"]["lower_acres"] is None


def test_interval_coverage_is_recomputed_from_released_rows(report):
    calibrated = [r for r in report["benchmarks"] if r["calibration"] is not None]
    assert len(calibrated) == report["calibration"]["evaluation_count"]
    covered = []
    for row in calibrated:
        fit = row["calibration"]
        assert not row["is_control"] and fit["last_training_year"] < int(row["date"][:4])
        if fit["lower_acres"] is not None:
            covered.append(fit["lower_acres"] <= row["observed_acres"] <= fit["upper_acres"])
    assert report["calibration"]["interval_count"] == len(covered)
    assert report["calibration"]["coverage_pct"] == round(100 * sum(covered) / len(covered), 1)
