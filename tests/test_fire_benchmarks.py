"""The historical scorecard must not infer fire spread from the expected labels."""

import json
from pathlib import Path

from src.api.routes.fire_risk import _fire_engine
from src.fire_risk import backtest


def test_scores_and_baselines_do_not_leak_expected_labels(tmp_path, monkeypatch):
    name = "california_wildfire_benchmarks.json"
    archive = json.loads((Path(backtest.config.data_dir) / name).read_text(encoding="utf-8"))
    source = archive["benchmarks"]
    assert len(source) == archive["metadata"]["total_benchmarks"] == 32
    by_year = sorted(source, key=lambda row: row["date"])
    cases = [by_year[0], by_year[-2], by_year[-1]]
    for case in cases:
        case["expected_risk_level"] = "extreme"
    monkeypatch.setattr(backtest.config, "data_dir", tmp_path)

    def evaluate():
        (tmp_path / name).write_text(json.dumps({"benchmarks": cases}), encoding="utf-8")
        return backtest.run_california_wildfire_backtest(_fire_engine)

    before = evaluate()
    for case in cases[1:]:
        case["expected_risk_level"] = "low"
        case["expected_red_flag"] = not case["expected_red_flag"]
    after = evaluate()
    for a, b in zip(before["benchmarks"], after["benchmarks"]):
        for field in ("predicted_acres", "predicted_red_flag", "predicted_risk_level"):
            assert a[field] == b[field]

    matrix = after["risk_confusion_matrix"]
    assert sum(matrix["counts"][matrix["labels"].index("low")]) == 2
    assert after["summary"]["majority_baseline_level"] == "low"
    assert after["summary"]["majority_baseline_accuracy_pct"] == 66.7
    comparison = after["temporal_comparison"]
    assert comparison["earlier_majority_level"] == "extreme"
    assert comparison["baseline_exact_pct"] == 0
    assert comparison["earlier_median_acres"] == by_year[0]["observed_acres"]
    assert comparison["later_count"] == 2
