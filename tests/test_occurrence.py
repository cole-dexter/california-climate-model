"""Offline contracts for reported wildfire occurrence at a station on a Pacific date."""

import math
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.fire_risk.occurrence import load_model, predict_occurrence, router

app = FastAPI()
app.include_router(router)
client = TestClient(app)
OUTLOOK = "/occurrence/outlook"
WEATHER = dict(risk_score=0.6, vpd_kpa=2.5, wind_ms=8.0, rain_7d_mm=1.2)


@pytest.fixture(scope="module")
def model():
    return load_model()


def test_summary_covers_only_eligible_station_days():
    response = client.get("/occurrence/summary")
    assert response.status_code == 200
    summary = response.json()
    assert summary["model_version"] and summary["scope"]
    assert summary["lag_days"] == 2 and summary["radius_km"] == 40
    assert summary["training_start"] < summary["training_end"] < summary["holdout_start"]
    assert (summary["holdout_start"], summary["holdout_end"]) == ("2026-01-01", "2026-11-30")

    stations = {s["station_id"]: s for s in summary["stations"]}
    assert len(stations) == len(summary["stations"]) == 13
    assert "KRDD" in stations and "KEKA" not in stations
    for station in stations.values():
        assert station["name"]
        assert 32 < station["latitude"] < 42 and -125 < station["longitude"] < -114
        dates = station["available_dates"]
        assert dates == sorted(set(dates))
        assert summary["holdout_start"] <= station["first_date"] == dates[0]
        assert dates[-1] == station["last_date"] <= summary["holdout_end"]
    assert sum(len(s["available_dates"]) for s in stations.values()) == 4109
    assert "2026-01-29" in stations["KBLU"]["available_dates"]
    assert "2026-01-30" not in stations["KBLU"]["available_dates"]


def test_summary_scores_models_on_the_same_binary_outcomes():
    summary = client.get("/occurrence/summary").json()
    for metrics in (summary["metrics"], summary["baseline"]):
        assert (metrics["n"], metrics["event_days"]) == (4109, 1109)
        assert metrics["observed"] == pytest.approx(1109 / 4109, abs=1e-4)
        assert 0 <= metrics["auc_low"] < metrics["auc"] < metrics["auc_high"] <= 1
        for key in ("matched_auc", "average_precision", "brier", "mean_prediction", "ece"):
            assert 0 <= metrics[key] <= 1
        bins = [b for b in metrics["reliability"] if b["n"]]
        assert sum(b["n"] for b in bins) == metrics["n"]
        for b in bins:
            assert 0 <= b["predicted"] <= 1 and 0 <= b["observed"] <= 1
        ece = sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in bins) / metrics["n"]
        assert metrics["ece"] == pytest.approx(ece, abs=2e-4)
    assert summary["baseline"]["matched_auc"] == pytest.approx(0.5)
    assert summary["metrics"]["auc"] > summary["baseline"]["auc"]


@pytest.mark.parametrize(
    "params,station,target,reports",
    [
        ({}, "KRDD", "2026-11-30", 0),
        ({"station_id": "KSAN"}, "KSAN", "2026-11-30", 0),
        ({"date": "2026-01-01"}, "KRDD", "2026-01-01", 0),
        ({"station_id": "KRDD", "date": "2026-06-06"}, "KRDD", "2026-06-06", 6),
        ({"station_id": "KRDD", "date": "2026-07-15"}, "KRDD", "2026-07-15", 0),
    ],
)
def test_historical_outlook_replays_lagged_weather(model, params, station, target, reports):
    response = client.get(OUTLOOK, params=params)
    assert response.status_code == 200
    row = response.json()
    assert row["status"] == "historical" and row["model_version"] and row["scope"]
    assert row["station_id"] == station and row["name"]
    assert row["target_date"] == target
    day = date.fromisoformat(target)
    weather_day = day - timedelta(days=2)
    assert row["weather_date"] == weather_day.isoformat()
    assert row["reports"] == reports
    assert row["observed"] is (reports > 0)
    assert 0 <= row["lower"] <= row["probability"] <= row["upper"] <= 1
    assert row["lower"] < row["upper"]
    assert 0 <= row["baseline_probability"] <= 1

    weather = row["weather"]
    assert math.isfinite(weather["temp_max_c"]) and 0 <= weather["rh_min_pct"] <= 100
    inputs = {field: weather[field] for field in WEATHER}
    replay = predict_occurrence(station, day, weather_day, model=model, **inputs)
    for field in ("probability", "lower", "upper", "baseline_probability"):
        assert row[field] == pytest.approx(replay[field], abs=1e-4)


def test_weather_gap_has_no_outlook():
    # Blue Canyon has observations for the preceding target date only.
    params = {"station_id": "KBLU", "date": "2026-01-29"}
    assert client.get(OUTLOOK, params=params).status_code == 200
    params["date"] = "2026-01-30"
    assert client.get(OUTLOOK, params=params).status_code == 404


@pytest.mark.parametrize(
    "params",
    [
        {"station_id": "KEKA"},
        {"station_id": "KXYZ"},
        {"date": "2025-11-30"},
        {"date": "2026-02-29"},
        {"date": "2026-12-01"},
        {"date": "2027-01-01"},
    ],
)
def test_archive_rejects_unsupported_queries(params):
    assert client.get(OUTLOOK, params=params).status_code == 422


def test_future_weather_changes_prediction_but_preserves_station_month_baseline(model):
    target = date(2027, 7, 1)
    args = ("KRDD", target, target - timedelta(days=2))
    dry = predict_occurrence(*args, model=model, **WEATHER)
    wet = predict_occurrence(*args, model=model, risk_score=0.1, vpd_kpa=0.2, wind_ms=1.0, rain_7d_mm=50.0)
    assert dry["baseline_probability"] == wet["baseline_probability"]
    assert dry["probability"] != wet["probability"]


@pytest.mark.parametrize(
    "station,target,lag",
    [
        ("KXYZ", date(2026, 5, 1), 2),
        ("KRDD", date(2025, 5, 1), 2),
        ("KRDD", date(2026, 12, 1), 2),
        ("KRDD", date(2026, 5, 1), 0),
        ("KRDD", date(2026, 5, 1), 1),
        ("KRDD", date(2026, 5, 1), 3),
    ],
)
def test_predictor_enforces_station_season_and_exact_lag(model, station, target, lag):
    with pytest.raises(ValueError):
        predict_occurrence(station, target, target - timedelta(days=lag), model=model, **WEATHER)


@pytest.mark.parametrize("field", WEATHER)
@pytest.mark.parametrize("invalid", [math.nan, math.inf, -math.inf, -1.0, 1e9])
def test_predictor_rejects_invalid_weather(model, field, invalid):
    with pytest.raises(ValueError):
        predict_occurrence("KRDD", date(2026, 7, 15), date(2026, 7, 13), model=model, **{**WEATHER, field: invalid})


def test_prediction_is_independent_of_holdout_records(tmp_path, monkeypatch):
    import shutil
    from src.utils.config import config

    # The fitted artifact can make predictions even without the historical weather and outcomes.
    artifact = tmp_path / "occurrence"
    artifact.mkdir()
    for name in ("model.json", "stations.csv", "evaluation.json"):
        shutil.copy(config.data_dir / "occurrence" / name, artifact / name)
    monkeypatch.setattr(config, "data_dir", tmp_path)
    assert client.get(OUTLOOK).status_code == 503
    args = dict(station_id="KRDD", target_date="2027-07-01", weather_date="2027-06-29", **WEATHER)
    response = client.post("/occurrence/predict", json=args)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "forecast" and result["weather"] == WEATHER
    assert "reports" not in result and "observed" not in result
    assert result["probability"] == pytest.approx(0.657225, abs=1e-5)
    assert result["lower"] == pytest.approx(0.577765, abs=1e-5)
    assert result["upper"] == pytest.approx(0.728753, abs=1e-5)
    assert result["units"]["wind_ms"] == "m/s"
    for change in (
        {"reports": 1},
        {"wind_ms": True},
        {"rain_7d_mm": None},
        {"weather_date": "2027-06-30"},
        {"vpd_kpa": 13},
    ):
        assert client.post("/occurrence/predict", json={**args, **change}).status_code == 422


def test_archived_model_and_metrics_match_full_holdout(model):
    from scripts.train_occurrence import HERE, FEATURES, read_data
    from sklearn.metrics import brier_score_loss, roc_auc_score

    train, test = read_data(HERE)
    assert train.day.max() < test.weather_day.min()
    assert train.month.max() == test.month.max() == 11
    assert int(train.event.sum()) == model["training_events"] == 7015
    assert len(train) == model["training_days"] == 22660
    assert len(test) == 4109 and int((test.event == 0).sum()) == 3000
    assert model["calibration"]["end"] == model["training_end"] == "2025-11-30"
    assert model["calibration"]["direct_brier"] < model["calibration"]["platt_brier"]
    assert not model["calibration"]["apply_platt"]
    results = []
    for row in test.itertuples(index=False):
        values = {f: getattr(row, f) for f in FEATURES}
        results.append(
            predict_occurrence(row.station_id, row.day.date(), row.weather_day.date(), model=model, **values)
        )
    p = [r["probability"] for r in results]
    baseline = [r["baseline_probability"] for r in results]
    assert roc_auc_score(test.event, baseline) == pytest.approx(0.789763, abs=1e-6)
    assert roc_auc_score(test.event, p) == pytest.approx(0.803838, abs=1e-6)
    assert brier_score_loss(test.event, p) == pytest.approx(0.163617, abs=1e-6)
    assert all(0 <= r["lower"] <= r["probability"] <= r["upper"] <= 1 for r in results)


def test_weather_windows_and_category_scaling_use_only_the_past():
    import pandas as pd
    from scripts.train_occurrence import HERE, FEATURES, design, read_data

    train, test = read_data(HERE)
    _, _, _, means, scales = design(train, test)
    assert means == train[FEATURES].mean().to_dict()
    assert scales == train[FEATURES].std().to_dict()
    # The first January forecast must use December weather rather than the last retained November date.
    raw = pd.read_csv(HERE / "daily_observations.csv.gz")
    rain = raw.loc[(raw.station == "RDD") & raw.day.between("2025-12-24", "2025-12-30"), "precip_in"]
    first = test.loc[test.station == "RDD"].iloc[0]
    assert len(rain) == 7 and first.rain_7d_mm == pytest.approx(rain.sum() * 25.4)


def test_mismatched_model_fails_closed(tmp_path, monkeypatch):
    import shutil
    from src.utils.config import config

    target = tmp_path / "occurrence"
    target.mkdir()
    for name in ("model.json", "stations.csv", "evaluation.json"):
        shutil.copy(config.data_dir / "occurrence" / name, target / name)
    (target / "model.json").write_text("{}")
    monkeypatch.setattr(config, "data_dir", tmp_path)
    response = client.post(
        "/occurrence/predict",
        json={"station_id": "KRDD", "target_date": "2027-07-01", "weather_date": "2027-06-29", **WEATHER},
    )
    assert response.status_code == 503
    assert "probability" not in response.json()
