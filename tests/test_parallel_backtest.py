"""Exact v2.7 reconstruction parity for both execution paths."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from src.climate.models import AtmosphericConditions, GeographicPoint
from src.fire_risk import backtest
from src.fire_risk.fire_indices import ROTHERMEL_FUEL_MODELS, calculate_rothermel_spread
from src.fire_risk.fire_risk_engine import FireRiskEngine

# dfd032dc7ce81fb61d3c4abeb401f01990ed1bf2, including provenance and uncertainty.
V27_REPORT_SHA256 = "91d571593867d6520c88326b02406b73ac65aee8ae21c1adf2ff26faab3d8806"
DATA = Path(__file__).resolve().parents[1] / "data"
NATIVE = pytest.mark.skipif(backtest._history_spread is None, reason="Requires the v2.8 Rust extension")


@pytest.fixture(scope="module")
def engine():
    return FireRiskEngine()


def digest(report):
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(canonical.encode()).hexdigest()


def test_python_fallback_matches_frozen_report(engine, monkeypatch):
    monkeypatch.setattr(backtest, "_history_spread", None)
    assert digest(backtest.run_california_wildfire_backtest(engine)) == V27_REPORT_SHA256


@NATIVE
def test_native_matches_every_field_and_uses_one_batch(engine, monkeypatch):
    native = backtest._history_spread
    batches = []

    def record(runs, drag):
        batches.append((len(runs), sum(len(r["hourly"]) for r in runs)))
        return native(runs, drag)

    monkeypatch.setattr(backtest, "_history_spread", record)
    result = backtest.run_california_wildfire_backtest(engine)
    assert batches == [(68, 1344)]
    assert digest(result) == V27_REPORT_SHA256
    assert result == backtest.run_california_wildfire_backtest(engine, use_rust=False)
    assert batches == [(68, 1344)]


def test_batched_inference_equals_individual_assessments(engine):
    cases = json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]
    requests = []
    for case in cases:
        runs = backtest._prepare_case(case)
        for run in (runs.profile, runs.observed):
            if run:
                requests.append(backtest._risk_input(run))
    assert len(requests) == 62
    assert engine.assess_fire_risk_batch([]) == []
    assert engine.assess_fire_risk_batch(requests) == [engine.assess_fire_risk(**vars(r)) for r in requests]


@NATIVE
def test_all_hourly_integrations_preserve_order_and_rounding():
    cases = json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]
    inputs, expected = [], []
    for case in reversed(cases):
        runs = backtest._prepare_case(case)
        for run in (runs.observed, runs.forecast, runs.profile):
            if run:
                inputs.append(run.native_inputs())
                expected.append(backtest._spread(case, run.point, run.hourly))
    assert backtest._history_spread(inputs, backtest._CONTAINMENT_DRAG) == expected


@NATIVE
def test_grid_rates_share_the_reference_physics():
    import _ca_climate_core as core

    site = GeographicPoint(35.0, -119.0, 750.0)
    # Include calm, rain, crown, spotting and the high-wind cap.
    rows = [
        (22.0, 50.0, 0.0, 0.0, 0.0, 10.0),
        (7.0, 99.0, 5.0, 270.0, 5.0, 32.0),
        (27.0, 10.0, 7.5, 38.25, 0.2, 8.5),
        (34.0, 17.0, 12.0, 179.95, 0.0, 7.0),
        (42.0, 6.0, 35.0, 200.0, 0.0, 2.5),
    ]
    fuels = list(reversed(ROTHERMEL_FUEL_MODELS))
    tables = core.spread_rates([ROTHERMEL_FUEL_MODELS[v] for v in fuels], site.elevation, rows)
    assert len(tables) == len(rows)
    for (t, rh, wind, heading, rain, fine), table in zip(rows, tables):
        assert len(table) == len(fuels)
        conditions = AtmosphericConditions(t, rh, 1013.25, wind, heading, rain, 0, 18, 0)
        for name, values in zip(fuels, table):
            step = calculate_rothermel_spread(site, conditions, name, fine, slope_deg=0, time_hours=1)
            assert values == (
                step["spread_rate_ms"],
                step["length_to_breadth_ratio"],
                step["spread_bearing_deg"],
                step["byram_intensity_kw_m"],
                step["flame_length_m"],
                1000 * step["max_spotting_km"],
            )
