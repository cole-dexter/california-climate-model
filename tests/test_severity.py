"""Offline release checks on final size, separate from occurrence and spread."""

from datetime import datetime
import csv
import gzip
import hashlib
import json

from fastapi.testclient import TestClient
import numpy as np
import pytest
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss

from src.api.main import app
from src.fire_risk import severity
from src.utils.config import config

client = TestClient(app)


def test_verify_actual_size_holdout():
    root = config.data_dir / "severity"
    source = json.loads((root / "source.json").read_text())
    incidents = root / "incidents.csv.gz"
    assert hashlib.sha256(incidents.read_bytes()).hexdigest() == source["sha256"]
    artifact = severity.model()
    y, p = [], []
    with gzip.open(incidents, "rt") as stream:
        for r in csv.DictReader(stream):
            if r["day"] < "2026-01-01":
                continue
            assert r["day"] <= "2026-11-30"
            m = datetime.fromisoformat(r["day"]).month
            x = severity.features(float(r["lat"]), float(r["lon"]), m, int(r["hour"]))
            p.append(severity.probability(x, artifact["coef"]))
            y.append(int(r["large"]))
    stats = client.get("/api/v1/severity/summary").json()
    assert stats["training_n"] == 15064
    assert stats["test_n"] == len(p) == 1949 and stats["test_events"] == sum(y) == 21
    assert stats["train_end"] < stats["test_start"]
    assert stats["auc"] == pytest.approx(roc_auc_score(y, p))
    assert stats["brier"] == pytest.approx(brier_score_loss(y, p))
    assert stats["average_precision"] == pytest.approx(average_precision_score(y, p))
    assert stats["mean_prediction"] == pytest.approx(np.mean(p))
    assert stats["observed"] == pytest.approx(np.mean(y))


def test_discovery_time_and_sparse_site_handling():
    url = "/api/v1/severity/outlook"
    point = dict(latitude=40.509, longitude=-122.292, month=7, hour=14)
    first = client.get(url, params=point).json()
    assert first["sample_within_50km"] >= 20
    assert 0 < first["lower"] < first["probability"] < first["upper"] < 1
    assert client.get(url, params={**point, "hour": 0}).json()["probability"] != first["probability"]
    for changes in (dict(latitude=31), dict(month=13), dict(hour=24), dict(latitude=34.14, longitude=-118.81)):
        assert client.get(url, params={**point, **changes}).status_code == 422


def test_missing_or_invalid_size_model_returns_unavailable(tmp_path, monkeypatch):
    severity.model.cache_clear()
    monkeypatch.setattr(config, "data_dir", tmp_path)
    root = tmp_path / "severity"
    root.mkdir()
    url = "/api/v1/severity/summary"
    assert client.get(url).status_code == 503
    (root / "model.json").write_text("{}")
    assert client.get(url).status_code == 503
