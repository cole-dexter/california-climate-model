"""Release tests for the WFIGS fire-out proxy and its distinct API contract."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from scripts import train_severity_discovery as training
from src.api.main import app
from src.fire_risk import severity
from src.utils.config import config

client = TestClient(app)
ENDPOINT = "/api/v1/severity"
POINT = dict(latitude=40.58, longitude=-122.39, month=7, hour=14)


def test_opt_in_outlook_and_distinct_target():
    url = ENDPOINT + "/outlook"
    original = client.get(url, params=POINT).json()
    stats = client.get(ENDPOINT + "/summary?with_size=true").json()
    assert stats["size_supported"] and stats["size_used"]
    assert "IncidentSize" in stats["size_note"] and "FinalAcres" in stats["size_note"]
    assert len(severity.model(True)["bootstrap"]) == 200
    rates = []
    for acres in [0.1, 1, 5]:
        response = client.get(url, params={**POINT, "discovery_acres": acres})
        assert response.status_code == 200
        result = response.json()
        assert result["discovery_acres"] == acres
        assert {k: result[k] for k in stats} == stats
        assert 0 < result["lower"] < result["probability"] < result["upper"] < 1
        rates.append(result["probability"])
    assert rates[0] < rates[1] < rates[2]
    assert client.get(url, params=POINT).json() == original
    assert "discovery_acres" not in original and "size_used" not in original
    assert original["test_n"] == 1949
    for size in (-1, 0, 100, 150, "nan", "inf"):
        assert client.get(url, params={**POINT, "discovery_acres": size}).status_code == 422
    sparse = dict(POINT, latitude=38.512, longitude=-121.493, discovery_acres=2)
    assert client.get(url, params=sparse).status_code == 422


def test_reconstruct_out_of_time_scores():
    source = json.loads(training.SOURCE.read_text())
    assert source["sha256"] == hashlib.sha256(training.DATA.read_bytes()).hexdigest()
    assert source["where"] == training.WHERE and source["fields"] == training.FIELDS
    data = pd.read_csv(training.DATA, parse_dates=["day", "out", "modified"])
    assert len(data) == source["included"] == 5501
    assert ((data.day <= data.out) & (data.out <= data.modified)).all()
    assert ((0 < data.initial) & (data.initial < 100)).all()
    stats = severity.model(True)["summary"]
    assert (stats["training_n"], stats["training_events"], stats["test_n"], stats["test_events"]) == (4248, 127, 773, 9)
    assert stats["final_overlap_n"] == data.large_final.count()
    assert stats["threshold_disagreements"] == ((data.large_final != data.large) & data.large_final.notna()).sum()
    x = np.array(
        [
            severity.features(r.lat, r.lon, r.day.month, r.hour) + [np.log10(1 + 10 * r.initial)]
            for r in data.itertuples()
        ]
    )
    y = data.large.to_numpy()
    for year, fold in enumerate([*stats["prior_years"], stats], start=2023):
        tr, te = training.split(data, year)
        assert (data.loc[tr, "modified"] <= f"{year - 1}-11-30").all()
        assert data.loc[te, "day"].between(f"{year}-01-01", f"{year}-11-30").all()
        assert tr.sum() == fold["training_n"] and y[tr].sum() == fold["training_events"]
        assert te.sum() == fold["test_n"] and y[te].sum() == fold["test_events"]
        assert ((data.day <= fold["train_end"]) & ~tr).any()  # Late revisions were withheld.
        assert sum(row["n"] for row in fold["calibration"]) == te.sum()
        assert sum(row["events"] for row in fold["calibration"]) == y[te].sum()
        groups = {"combined": x, "location_time": x[:, :-1], "size_only": x[:, -1:]}
        for name, matrix in groups.items():
            fit = LogisticRegression(max_iter=400, tol=1e-9).fit(matrix[tr], y[tr])
            p = fit.predict_proba(matrix[te])[:, 1]
            score = fold if name == "combined" else fold["baselines"][name]
            assert score["auc"] == pytest.approx(roc_auc_score(y[te], p))
            assert score["brier"] == pytest.approx(brier_score_loss(y[te], p))
            assert score["average_precision"] == pytest.approx(average_precision_score(y[te], p))
            assert score["mean_prediction"] == pytest.approx(p.mean())
            if year == 2026 and name == "combined":
                serving = [severity.probability(row, severity.model(True)["coef"]) for row in matrix[te]]
                np.testing.assert_allclose(serving, p, rtol=1e-6)
        for name, delta in fold["brier_difference"].items():
            assert delta["difference"] == pytest.approx(fold["brier"] - fold["baselines"][name]["brier"])
            assert delta["lower"] <= delta["difference"] <= delta["upper"]


def test_proxy_never_silently_substitutes_original(tmp_path, monkeypatch):
    original = (config.data_dir / "severity/model.json").read_text()
    monkeypatch.setattr(config, "data_dir", tmp_path)
    directory = tmp_path / "severity"
    directory.mkdir()
    severity.model.cache_clear()
    url = ENDPOINT + "/outlook"
    assert client.get(url, params={**POINT, "discovery_acres": 1}).status_code == 503
    (directory / "discovery_model.json").write_text(original)
    assert client.get(ENDPOINT + "/summary?with_size=true").status_code == 503
