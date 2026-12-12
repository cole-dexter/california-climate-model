"""Historical reconstructions, archived weather comparisons and rolling acreage diagnostics."""

from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import spearmanr

from ..climate.models import GeographicPoint, AtmosphericConditions
from ..data_ingestion.historical_weather import benchmark_weather
from ..utils.config import config
from .fire_indices import ROTHERMEL_FUEL_MODELS, evaluate_fire_weather_indices, simulate_multi_hour_fire_spread
from .fire_risk_engine import FireRiskEngine, RiskInput

try:
    from _ca_climate_core import history_spread as _history_spread
except ImportError:  # Optional extension, including wheels built before v2.8.
    _history_spread = None

_CONTAINMENT_DRAG = 0.18

Row = dict[str, Any]
_CONFLICTS = {"date_mismatch", "acreage_conflict"}
RISK_RANK = {
    "low": 0,
    "moderate": 1,
    "high": 2,
    "very_high": 3,
    "extreme": 4,
}


def _build_hourly_conditions(profile: Row, hours: int) -> list[AtmosphericConditions]:
    """Reproduce the synthetic weather profile used in the v2.4 comparison."""
    conditions: list[AtmosphericConditions] = []
    t_mean = profile["temp_mean_c"]
    t_amp = profile["temp_diurnal_amp_c"]
    rh_mean = profile["rh_mean_pct"]
    rh_amp = profile["rh_diurnal_amp_pct"]
    w_mean = profile["wind_mean_ms"]
    w_peak = profile["wind_peak_ms"]
    w_dir = profile["wind_direction_deg"]
    thermal_belt = profile.get("offshore_thermal_belt", False)

    for hr in range(hours):
        phase = math.sin(2.0 * math.pi * (hr - 1.5) / max(hours, 12))
        if thermal_belt:
            temp = t_mean + 0.65 * t_amp * phase
            rh = max(5.0, rh_mean - 0.55 * rh_amp * phase)
            wind = w_mean + 0.65 * (w_peak - w_mean) * max(-0.4, phase)
        else:
            temp = t_mean + t_amp * phase
            rh = max(6.0, min(95.0, rh_mean - rh_amp * phase))
            wind = max(0.8, w_mean + (w_peak - w_mean) * max(-0.5, phase))

        conditions.append(
            AtmosphericConditions(
                temperature=round(temp, 2),
                humidity=round(rh, 1),
                pressure=1012.0,
                wind_speed=round(wind, 2),
                wind_direction=w_dir,
                precipitation=0.0,
                cloud_cover=8.0,
                visibility=18.0,
                uv_index=7.0 if phase > 0 else 1.0,
            )
        )
    return conditions


def _temporal_comparison(rows: list[Row], split_year: int = 2020) -> Row | None:
    """Score later cases against constant predictions learned only from earlier cases.

    The event profiles are historical reconstructions, not an untouched forecast set.
    """
    earlier = [row for row in rows if int(row["date"][:4]) < split_year]
    later = [row for row in rows if int(row["date"][:4]) >= split_year]
    if not earlier or not later:
        return None
    majority = Counter(r["expected_risk_level"] for r in earlier).most_common(1)[0][0]
    median_acres = float(np.median([r["observed_acres"] for r in earlier]))
    return {
        "split_year": split_year,
        "earlier_count": len(earlier),
        "later_count": len(later),
        "earlier_majority_level": majority,
        "earlier_median_acres": median_acres,
        "model_exact_pct": round(
            100 * sum(r["predicted_risk_level"] == r["expected_risk_level"] for r in later) / len(later), 1
        ),
        "baseline_exact_pct": round(100 * sum(r["expected_risk_level"] == majority for r in later) / len(later), 1),
        "model_median_factor_error": _area_scores(later)["median_factor_error"],
        "baseline_median_factor_error": _area_scores([{**r, "predicted_acres": median_acres} for r in later])[
            "median_factor_error"
        ],
    }


def _area_scores(rows: list[Row], field: str = "predicted_acres") -> Row:
    """Compute from unrounded ratios. Constant or tiny samples have undefined correlations."""
    if not rows:
        return {"total_fires_tested": 0}
    obs = np.array([r["observed_acres"] for r in rows])
    pred = np.array([r[field] for r in rows])
    ratio = pred / obs
    factors = np.maximum(ratio, 1 / ratio)
    x, y = np.log10(obs), np.log10(pred)
    errors = y - x
    varying = len(rows) >= 3 and np.ptp(x) > 0
    correlate = varying and np.ptp(y) > 0
    return {
        "total_fires_tested": len(rows),
        "r2_log10_acres": round(float(1 - np.mean(errors**2) / np.var(x)), 4) if varying else None,
        "pearson_r_log10_acres": round(float(np.corrcoef(x, y)[0, 1]), 4) if correlate else None,
        "spearman_rho": round(float(spearmanr(x, y).statistic), 4) if correlate else None,
        "log10_rmse": round(float(np.sqrt(np.mean(errors**2))), 4),
        "mean_absolute_error_acres": round(float(np.mean(np.abs(pred - obs))), 1),
        "geometric_ratio": round(float(10 ** np.mean(errors)), 4),
        "over_count": int((ratio > 1).sum()),
        "under_count": int((ratio < 1).sum()),
        "median_factor_error": round(float(np.median(factors)), 2),
        "factor_of_2_accuracy_pct": round(100 * float(np.mean(factors <= 2)), 1),
        "factor_of_3_accuracy_pct": round(100 * float(np.mean(factors <= 3)), 1),
    }


def _scorecard(rows: list[Row]) -> tuple[Row, Row]:
    labels = list(RISK_RANK)
    confusion = np.zeros((len(labels), len(labels)), dtype=int)
    flag_matches = 0
    within_one = 0
    for r in rows:
        expected, predicted = RISK_RANK[r["expected_risk_level"]], RISK_RANK[r["predicted_risk_level"]]
        confusion[expected, predicted] += 1
        within_one += abs(expected - predicted) <= 1
        flag_matches += r["predicted_red_flag"] == r["expected_red_flag"]
    scores = _area_scores(rows)
    if rows:
        size = len(rows)
        counts = confusion.sum(axis=1)
        scores.update(
            risk_level_accuracy_pct=round(100 * int(confusion.trace()) / size, 1),
            risk_level_within_one_pct=round(100 * within_one / size, 1),
            majority_baseline_accuracy_pct=round(100 * int(counts.max()) / size, 1),
            majority_baseline_level=labels[int(counts.argmax())],
            red_flag_accuracy_pct=round(100 * flag_matches / size, 1),
        )
    return scores, {"labels": labels, "counts": confusion.tolist()}


def _prior_year_comparison(fires: list[Row], first_test_year: int = 2020) -> Row:
    """Estimate log bias and a central 80% residual interval using strictly earlier fires."""
    scored = []
    for row in fires:
        row["calibration"] = None
        year = int(row["date"][:4])
        if year < first_test_year:
            continue
        # Airport observations and synthetic profiles have very different residuals.
        # Never apply a correction learned on one weather source to another.
        prior = [
            r
            for r in fires
            if int(r["date"][:4]) < year
            and r["target_status"] not in _CONFLICTS
            and r["weather_source"] == row["weather_source"]
        ]
        if not prior:
            continue
        same_horizon = [r["observed_acres"] for r in prior if r["run_hours"] == row["run_hours"]]
        residuals = sorted(math.log(r["observed_acres"] / r["predicted_acres"]) for r in prior)
        raw = row["predicted_acres"]
        adjusted = raw * math.exp(float(np.median(residuals)))
        # Two-sided order statistics. Each tail has at most floor((n+1)/10)
        # possible test ranks under exchangeability. No finite interval for n < 9.
        rank = (len(prior) + 1) // 10
        lower = upper = covered = None
        if rank:
            lower = round(raw * math.exp(residuals[rank - 1]), 2)
            upper = round(raw * math.exp(residuals[-rank]), 2)
            covered = lower <= row["observed_acres"] <= upper
        row["calibration"] = {
            "training_count": len(prior),
            "last_training_year": max(int(r["date"][:4]) for r in prior),
            "adjusted_acres": round(adjusted, 2),
            "prior_median_acres": float(np.median([r["observed_acres"] for r in prior])),
            "prior_horizon_acres": float(np.median(same_horizon)) if same_horizon else None,
            "lower_acres": lower,
            "upper_acres": upper,
            "covered": covered,
        }
        scored.append({**row, **row["calibration"]})

    intervals = [r for r in scored if r["covered"] is not None]
    matched = [r for r in scored if r["prior_horizon_acres"] is not None]
    widths = [r["upper_acres"] - r["lower_acres"] for r in intervals]
    nonconflicting = [r for r in scored if r["target_status"] not in _CONFLICTS]
    return {
        "first_test_year": first_test_year,
        "evaluation_count": len(scored),
        "eligible_count": sum(int(r["date"][:4]) >= first_test_year for r in fires),
        "raw": _area_scores(scored),
        "adjusted": _area_scores(scored, "adjusted_acres"),
        "prior_median": _area_scores(scored, "prior_median_acres"),
        "prior_horizon_median": _area_scores(matched, "prior_horizon_acres"),
        "nominal_coverage_pct": 80,
        "interval_count": len(intervals),
        "median_interval_width_acres": round(float(np.median(widths)), 1) if widths else None,
        "coverage_pct": round(100 * sum(r["covered"] for r in intervals) / len(intervals), 1) if intervals else None,
        "without_timing_conflicts": {
            "raw": _area_scores(nonconflicting),
            "adjusted": _area_scores(nonconflicting, "adjusted_acres"),
        },
    }


def _timing_audit(case: Row, record: Row | None) -> tuple[str, Row | None]:
    """Adjacent incident updates bracket time, not necessarily the actual area."""
    if case["regime"] == "low_severity_control":
        return "control", None
    if not record or int(record["horizon_h"]) != case["run_hours"]:
        return "unverified", None
    audit = {
        key: record[key]
        for key in (
            "cal_fire_start",
            "nominal_end",
            "prior_time",
            "next_time",
            "incident_url",
            "prior_url",
            "next_url",
        )
    }
    audit["prior_acres"] = int(record["prior_acres"])
    audit["next_acres"] = int(record["next_acres"])
    if case["date"] != audit["cal_fire_start"][:10]:
        return "date_mismatch", audit
    lo, hi = sorted((audit["prior_acres"], audit["next_acres"]))
    return ("bracketed" if lo <= case["observed_acres"] <= hi else "acreage_conflict"), audit


def _spread(case: Row, pt: GeographicPoint, hourly: list[AtmosphericConditions]) -> Row:
    return simulate_multi_hour_fire_spread(
        ignition_point=pt,
        hourly_conditions=hourly,
        vegetation_type=case["vegetation_type"],
        slope_deg=float(case["slope_deg"]),
        days_since_rain=int(case["days_since_rain"]),
        month=int(case["month"]),
        containment_drag=_CONTAINMENT_DRAG,
        dead_fuel_multiplier=float(case.get("dead_fuel_multiplier", 1.0)),
        wui_barrier_fraction=float(case.get("wui_barrier_fraction", 0.0)),
    )


def _acres(spread: Row) -> float:
    # Preserve the original floor for log comparisons.
    return max(1.0, float(spread["predicted_area_acres"]))


@dataclass
class _Run:
    case: Row
    point: GeographicPoint
    hourly: list[AtmosphericConditions]
    times: list[str]
    spread: Row = field(init=False)
    risk: Row = field(init=False)

    def native_inputs(self) -> Row:
        """Only model inputs cross the native boundary. Labels never enter the solver."""
        case = self.case
        return {
            "hourly": self.hourly,
            "fuel": ROTHERMEL_FUEL_MODELS.get(case["vegetation_type"], ROTHERMEL_FUEL_MODELS["chaparral"]),
            "elevation_m": self.point.elevation,
            "slope_deg": float(case["slope_deg"]),
            "days_since_rain": int(case["days_since_rain"]),
            "month": int(case["month"]),
            "dead_fuel_multiplier": float(case.get("dead_fuel_multiplier", 1.0)),
            "wui_barrier_fraction": float(case.get("wui_barrier_fraction", 0.0)),
        }


@dataclass
class _Case:
    profile: _Run
    observed: _Run | None
    forecast: _Run | None
    weather: Row
    forecast_weather: Row


def _prepare_case(case: Row) -> _Case:
    pt = GeographicPoint(case["latitude"], case["longitude"], case["elevation_m"])
    hourly, meta = benchmark_weather(case)
    forecast, forecast_meta = benchmark_weather(case, "forecast")
    profile = _build_hourly_conditions(case["weather_profile"], int(case["run_hours"]))
    return _Case(
        _Run(case, pt, profile, []),
        _Run(case, pt, hourly, meta["valid_times"]) if hourly else None,
        _Run(case, pt, forecast, forecast_meta["valid_times"]) if forecast else None,
        meta,
        forecast_meta,
    )


def _risk_input(run: _Run) -> RiskInput:
    case, hourly, times = run.case, run.hourly, run.times
    # This peak is known only after the reconstruction window ends.
    peak = max(range(len(hourly)), key=lambda h: hourly[h].vpd_kpa * (1 + 0.15 * hourly[h].wind_speed))
    when = datetime.fromisoformat(times[peak] if times else f"{case['date']}T15:00:00")
    dry_days = int(case["days_since_rain"])
    indices = evaluate_fire_weather_indices(
        hourly[peak],
        month=when.month,
        days_since_rain=dry_days,
        rain_24h_mm=sum(c.precipitation for c in hourly[max(0, peak - 23) : peak + 1]),
    )
    return RiskInput(
        run.point,
        hourly[peak],
        days_since_rain=dry_days,
        seasonal_precipitation=120.0 if dry_days > 60 else 380.0,
        assessment_time=when,
        fire_indices=indices,
    )


def _simulate(engine: FireRiskEngine, cases: list[_Case], use_rust: bool) -> None:
    """Batch independent integrations, then score only the runs with tier diagnostics."""
    runs = [run for case in cases for run in (case.profile, case.observed, case.forecast) if run]
    if use_rust and _history_spread is not None:
        results = _history_spread([run.native_inputs() for run in runs], _CONTAINMENT_DRAG)
        for run, result in zip(runs, results):
            run.spread = result
    else:
        for run in runs:
            run.spread = _spread(run.case, run.point, run.hourly)

    scored = [run for case in cases for run in (case.profile, case.observed) if run]
    inputs = [_risk_input(run) for run in scored]
    if type(engine) is FireRiskEngine:
        assessments = engine.assess_fire_risk_batch(inputs)
    else:
        # Preserve custom per-case scoring for injected engines.
        assessments = [engine.assess_fire_risk(**vars(request)) for request in inputs]
    for run, request, assessment in zip(scored, inputs, assessments):
        run.risk = {
            "predicted_risk_level": assessment.risk_level.value,
            "predicted_red_flag": request.fire_indices.red_flag_warning,
            "fwi": request.fire_indices.fwi,
        }


def _case_results(runs: _Case, audit: Row | None, legacy: Row | None) -> tuple[Row, Row]:
    case = runs.profile.case
    main = runs.observed or runs.profile
    spread = main.spread
    target_status, timing = _timing_audit(case, audit)
    pred = _acres(spread)
    actual = float(case["observed_acres"])
    ratio = pred / actual
    fields = (
        "id",
        "name",
        "date",
        "latitude",
        "longitude",
        "regime",
        "vegetation_type",
        "run_hours",
        "observed_acres",
        "expected_risk_level",
        "expected_red_flag",
    )
    row = {
        **{k: case[k] for k in fields},
        **main.risk,
        "is_control": target_status == "control",
        "target_status": target_status,
        "timing_audit": timing,
        "weather_source": "observed" if runs.observed else "profile",
        "weather": runs.weather,
        "forecast_weather": runs.forecast_weather,
        "forecast_acres": _acres(runs.forecast.spread) if runs.forecast else None,
        "profile_acres": _acres(runs.profile.spread),
        "v24_acres": legacy["predicted_acres"] if legacy else None,
        "calibration": None,
        "predicted_acres": pred,
        "pred_to_obs_ratio": round(ratio, 4),
        "abs_factor_error": round(max(ratio, 1 / ratio), 2),
        "log10_error": round(abs(math.log10(ratio)), 3),
        "within_factor_2": 0.5 <= ratio <= 2,
        "within_factor_3": 1 / 3 <= ratio <= 3,
        **{
            k: spread[k]
            for k in (
                "crown_fire_regime",
                "peak_haines_index",
                "peak_erc_index",
                "pyrocb_potential",
                "peak_spread_rate_ms",
                "peak_flame_length_m",
                "peak_spotting_km",
            )
        },
    }
    return row, {**row, **runs.profile.risk, "predicted_acres": row["profile_acres"], "weather_source": "profile"}


def _weather_comparison(fires: list[Row]) -> Row:
    """Restrict paired comparisons to identical fires and complete weather windows."""
    observed = [r for r in fires if r["weather_source"] == "observed"]
    paired = [
        r
        for r in observed
        if r["forecast_acres"] is not None and r["forecast_weather"]["valid_times"] == r["weather"]["valid_times"]
    ]
    documented = [r for r in observed if r["weather"]["timing"] == "documented"]
    return {
        "observed": _area_scores(observed),
        "same_cases_profile": _area_scores(observed, "profile_acres"),
        "profile_fallback": _area_scores([r for r in fires if r["weather_source"] == "profile"]),
        "documented_start_count": len(documented),
        "documented_start": _area_scores(documented),
        "date_only": _area_scores([r for r in observed if r["weather"]["timing"] == "date_only"]),
        "all_forecasts": _area_scores([r for r in fires if r["forecast_acres"] is not None], "forecast_acres"),
        "forecast": _area_scores(paired, "forecast_acres"),
        "same_cases_observed": _area_scores(paired),
    }


def run_california_wildfire_backtest(fire_engine: FireRiskEngine | None = None, *, use_rust: bool = True) -> Row:
    """Compare historical simulations to stored targets. No model parameters are updated."""
    engine = fire_engine or FireRiskEngine()
    folder = Path(config.data_dir)
    archive = (folder / "california_wildfire_benchmarks.json").read_bytes().replace(b"\r\n", b"\n")
    cases = json.loads(archive)["benchmarks"]
    audits = {}
    timing = folder / "benchmark_timing.csv"
    if timing.is_file():
        with timing.open(encoding="utf-8", newline="") as source:
            audits = {row["id"]: row for row in csv.DictReader(source)}
    # Only compare frozen v2.4 predictions against their original archive.
    snapshot = folder / "benchmark_v24.json"
    legacy = json.loads(snapshot.read_text(encoding="utf-8")) if snapshot.is_file() else {}
    frozen = legacy["cases"] if legacy.get("input_sha256") == hashlib.sha256(archive).hexdigest() else {}

    prepared = [_prepare_case(case) for case in cases]
    _simulate(engine, prepared, use_rust)
    rows, profiles = [], []
    for runs in prepared:
        key = runs.profile.case["id"]
        row, profile = _case_results(runs, audits.get(key), frozen.get(key))
        rows.append(row)
        profiles.append(profile)

    fires = [r for r in rows if not r["is_control"]]
    controls = [r for r in rows if r["is_control"]]
    summary, matrix = _scorecard(rows)
    fire_summary, fire_matrix = _scorecard(fires)
    regimes = {}
    for name in dict.fromkeys(r["regime"] for r in rows):
        scores = _area_scores([r for r in rows if r["regime"] == name])
        regimes[name] = {
            "count": scores["total_fires_tested"],
            "median_factor_error": scores["median_factor_error"],
            "factor_of_2_pct": scores["factor_of_2_accuracy_pct"],
            "factor_of_3_pct": scores["factor_of_3_accuracy_pct"],
        }

    legacy_scores = None
    if frozen:
        old = [{**r, **frozen[r["id"]]} for r in rows]
        legacy_scores = {
            "version": legacy["version"],
            "summary": _scorecard(old)[0],
            "fire_summary": _scorecard([r for r in old if not r["is_control"]])[0],
        }
    calibration = _prior_year_comparison(fires)
    profile_fires = [r for r in profiles if not r["is_control"]]
    return {
        "summary": summary,
        "risk_confusion_matrix": matrix,
        "temporal_comparison": _temporal_comparison(rows),
        "regime_breakdown": regimes,
        "benchmarks": rows,
        "fire_summary": fire_summary,
        "fire_risk_confusion_matrix": fire_matrix,
        "control_summary": _scorecard(controls)[0],
        "weather_counts": {name: sum(r["weather_source"] == name for r in rows) for name in ("profile", "observed")},
        "target_counts": {
            name: sum(r["target_status"] == name for r in rows)
            for name in (
                "unverified",
                "date_mismatch",
                "acreage_conflict",
                "bracketed",
                "control",
            )
        },
        "weather_comparison": _weather_comparison(fires),
        "calibration": calibration,
        "legacy_v24": legacy_scores,
        "profile_summary": _scorecard(profiles)[0],
        "profile_fire_summary": _scorecard(profile_fires)[0],
        "profile_calibration": _prior_year_comparison(profile_fires),
    }
