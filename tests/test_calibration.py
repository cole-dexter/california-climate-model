"""Walk-forward calibration tests with offline station artifacts and an isolated ledger."""

from datetime import date, datetime, time, timedelta, timezone
import json

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.db.models import DiscoveryForecast as Forecast
from src.fire_risk import calibration as c
from src.fire_risk import occurrence, prospective

DAY = timedelta(days=1)
TARGET = date(2027, 7, 15)
SITES = {"A": {"latitude": 40}, "B": {"latitude": 41}, "C": {"latitude": 33}}


def example(age, station="A", event=True):
    return c.Observation(TARGET - age * DAY, station, 0.5, 0.4, event)


def test_no_leakage_at_verification_window_edges_and_year_boundary():
    history = [example(d) for d in (-1, 0, 1, 7, 8, 99)]
    assert c.Correction(TARGET, history, SITES).estimate("A", 0.4)["probability"] == 0.4
    history += [example(9), example(98), example(9, "B"), example(9, "C", False)]
    correction = c.Correction(TARGET, history, SITES).estimate("A", 0.4)
    assert correction["station_n"] == 2
    assert correction["peer_n"] == 1
    assert correction["cutoff"] == "2027-07-06" and correction["probability"] > 0.4
    recent = c.Observation(date(2026, 11, 30), "A", 0.5, 0.4, True)
    january = c.Correction(date(2027, 1, 1), [recent], SITES)
    assert january.estimate("A", 0.4)["station_n"] == 0


def test_replay_predictions_independent_of_todays_and_future_outcomes():
    original = [example(d) for d in range(30)]
    changed = [example(d, event=d >= 8) for d in reversed(range(30))]
    first = c.replay(original, SITES)
    second = c.replay(changed, SITES)
    assert [r.experimental for r in first] == [r.experimental for r in second]
    assert first[0].experimental == first[0].original
    assert first[-1].experimental > first[-1].original
    peers = c.Correction(TARGET, [example(10, "B")], SITES)
    assert peers.estimate("A", 0.5)["probability"] > 0.5
    assert peers.estimate("C", 0.5)["probability"] == 0.5
    saturated = c.Correction(TARGET, [example(d) for d in range(9, 99)], SITES)
    assert saturated.estimate("A", 0.5)["probability"] == pytest.approx(2 / 3)


def test_archive_and_paired_research_gate():
    data = c.calibration_report()
    json.dumps(data, allow_nan=False)
    archived = occurrence.get_occurrence_summary()
    assert data["prospective"] is False
    assert data["metrics"]["original"]["brier"] == pytest.approx(archived["metrics"]["brier"])
    assert data["metrics"]["seasonal"]["brier"] == pytest.approx(archived["baseline"]["brier"])
    assert data["metrics"]["experimental"]["brier"] == pytest.approx(0.15292037)
    assert data["metrics"]["original"]["ece"] == pytest.approx(archived["metrics"]["ece"])
    for score in data["metrics"].values():
        bins = score["reliability"]
        assert sum(row["n"] for row in bins) == data["n"]
        ece = sum(abs(row["predicted"] - row["observed"]) * row["n"] for row in bins) / data["n"]
        assert score["ece"] == pytest.approx(ece)
    assert data["event_days"] == 1109 and data["n"] == 4109 and data["expected_days"] == 4676
    assert sum(s["n"] for s in data["stations"]) == sum(m["n"] for m in data["months"]) == data["n"]
    assert data["gate"]["status"] == "hold" and not data["gate"]["checks"]["bias"]
    for key, ci in data["comparisons"].items():
        assert ci["weeks"] == 48 and ci["lower"] <= ci["difference"] <= ci["upper"]
        assert ci["difference"] == pytest.approx(
            data["metrics"]["experimental"]["brier"] - data["metrics"][key]["brier"]
        )
    eureka = next(s for s in data["stations"] if s["station_id"] == "KEKA")
    assert eureka["coverage"] == 0 and eureka["observed_rate"] is None and eureka["metrics"] == {}
    assert all(m["flags"] == ["low_coverage"] for m in eureka["series"])


def test_alerts_distinguish_missing_coverage_from_event_rate():
    high = [example(d) for d in range(25)]
    low = [example(d, event=False) for d in range(25)]
    assert c._alerts([], 30, None) == ["low_coverage"]
    assert c._alerts(high, 30, 1) == ["coverage_drop", "high_rate"]
    assert c._alerts(low, 30, 0.7) == ["low_rate"]
    assert c._alerts(high[:19], 19, None) == []


def past(age, verification, model=None, network=None):
    hashes = occurrence.get_occurrence_summary()["sha256"]
    target = TARGET - age * DAY
    return Forecast(
        station_id="KRDD",
        target_date=target,
        issued_utc=datetime.combine(target - DAY, time(15)),
        model_version="old",
        model_sha256=model or hashes["model.json"],
        network_sha256=network or hashes["stations.csv"],
        inputs_json="{}",
        probability=0.3,
        baseline_probability=0.2,
        reports=1,
        verified_utc=verification,
    )


def test_prospective_estimate_is_locked_before_target_and_never_backfilled(monkeypatch):
    db = create_engine("sqlite://")
    Forecast.__table__.create(db)
    entered = datetime(2027, 7, 14, 14)
    with Session(db) as session:
        session.add_all(
            [
                past(9, entered),
                past(10, entered + DAY),
                past(11, entered, model="b" * 64),
                past(12, entered, network="c" * 64),
                past(13, None),
                past(14, entered - 12 * DAY),
            ]
        )
        session.commit()
        assert prospective.scorecard(session)["experimental_calibration"]["issued"] == 0
        monkeypatch.setattr(prospective, "_now", lambda: datetime(2027, 7, 14, 18, tzinfo=timezone.utc))
        body = "station,day,max_temp_f,min_rh,max_wind_speed_kts,precip_in\n"
        body += "".join(f"RDD,{TARGET - d * DAY},85,25,10,0.01\n" for d in range(2, 13))
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body))) as client:
            assert prospective.issue(session, client)["issued"] == 1
        forecast = session.scalar(select(Forecast).where(Forecast.target_date == TARGET))
        before = forecast.inputs_json
        candidate = json.loads(before)["calibration"]
        assert candidate["station_n"] == 1 and candidate["peer_n"] == 0
        assert candidate["probability"] > forecast.probability
        assert prospective.scorecard(session)["experimental_calibration"]["pending"] == 1

        monkeypatch.setattr(prospective, "_now", lambda: datetime(2027, 7, 23, 18, tzinfo=timezone.utc))

        def reply(request):
            return httpx.Response(
                200, json={"count": 0} if "returnCountOnly" in request.url.params else {"features": []}
            )

        with httpx.Client(transport=httpx.MockTransport(reply)) as client:
            assert prospective.verify(session, client)["verified"] == 1
        assert forecast.inputs_json == before
        trial = prospective.scorecard(session)["experimental_calibration"]
        assert trial["issued"] == trial["scored"] == 1 and trial["pending"] == 0
        (group,) = trial["groups"]
        assert group["prospective"] and group["n"] == 1 and group["gate"]["status"] == "hold"
        assert group["metrics"]["experimental"]["brier"] == pytest.approx(candidate["probability"] ** 2)
        assert group["metrics"]["original"]["brier"] == pytest.approx(forecast.probability**2)
        assert group["comparisons"]["original"]["upper"] is None
        assert "stations" not in group and "months" not in group and "alerts" not in group
    db.dispose()
