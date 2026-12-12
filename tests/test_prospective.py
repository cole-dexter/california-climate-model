"""Offline issuance, delayed verification and station-level scoring contracts."""

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.db.models import DiscoveryForecast as Forecast
from src.fire_risk import prospective as p

TARGET = date(2027, 7, 15)
END = date(2027, 7, 13)
DAY = timedelta(days=1)
HEADER = "station,day,max_temp_f,min_rh,max_wind_speed_kts,precip_in\n"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Forecast.__table__.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def clock(monkeypatch, when):
    utc = datetime.fromisoformat(when).replace(tzinfo=timezone.utc)
    monkeypatch.setattr(p, "_now", lambda: utc)


def observations(station="RDD", days=11, end=END):
    return "".join(f"{station},{end - i * DAY},85,25,10,0.01\n" for i in range(days))


def iem(body):
    def get(request):
        assert str(request.url).split("?")[0] == p.IEM
        params = request.url.params
        assert params["network"] == "CA_ASOS"
        assert (params["year2"], params["month2"], params["day2"]) == ("2027", "7", "13")
        return httpx.Response(200, text=HEADER + body)

    return httpx.Client(transport=httpx.MockTransport(get))


def report(object_id=1, incident="A", day=TARGET, lat=40.509, lon=-122.2934):
    timestamp = datetime(day.year, day.month, day.day, 15, tzinfo=timezone.utc)
    return {
        "attributes": {
            "OBJECTID": object_id,
            "IrwinID": incident,
            "FireDiscoveryDateTime": int(timestamp.timestamp() * 1000),
            "InitialLatitude": lat,
            "InitialLongitude": lon,
        }
    }


def wfigs(payload, count=None, requests=None):
    def get(request):
        assert str(request.url).split("?")[0] == p.WFIGS
        if requests is not None:
            requests.append(request)
        if "returnCountOnly" in request.url.params:
            return httpx.Response(200, json={"count": len(payload["features"]) if count is None else count})
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(get))


def pending_forecast(station="KRDD", target=TARGET, model="a" * 64):
    summary = p.occurrence.get_occurrence_summary()
    return Forecast(
        station_id=station,
        target_date=target,
        issued_utc=datetime.combine(target - DAY, datetime.min.time()) + timedelta(hours=16),
        model_version="test",
        model_sha256=model,
        network_sha256=summary["sha256"]["stations.csv"],
        inputs_json="{}",
        probability=0.25,
        baseline_probability=0.5,
    )


def test_full_issue_verify_and_idempotence(session, monkeypatch):
    # It is still July 14 locally. Both the target and inputs must use the Pacific calendar.
    clock(monkeypatch, "2027-07-15T06:55")
    assert p.scorecard(session)["metrics"] == []
    weather = observations() + observations("SAN")
    with iem(weather + "RDD,2027-07-14,111,5,99,10\nRDD,2027-07-15,110,1,99,20\n") as client:
        first = p.issue(session, client)
    session.commit()
    assert first["target"] == TARGET.isoformat() and first["issued"] == 2
    assert "KBFL" in first["skipped"]
    rows = session.scalars(select(Forecast).order_by(Forecast.station_id)).all()
    assert [r.station_id for r in rows] == ["KRDD", "KSAN"]
    for row in rows:
        assert row.target_date == TARGET and row.issued_utc == datetime(2027, 7, 15, 6, 55)
        meta = json.loads(row.inputs_json)
        assert meta["weather_date"] == END.isoformat()
        assert meta["weather"]["wind_ms"] == pytest.approx(10 * 1852 / 3600)
        assert meta["weather"]["rain_7d_mm"] == pytest.approx(7 * 0.01 * 25.4)
        assert len(meta["source_sha256"]) == len(row.model_sha256) == len(row.network_sha256) == 64
        expected = p.occurrence.predict_occurrence(
            row.station_id, TARGET, END, model=p.occurrence.load_model(), **meta["weather"]
        )
        assert row.probability == expected["probability"]
        assert row.baseline_probability == expected["baseline_probability"]
    original = rows[0].probability
    with iem(observations("BFL", days=10) + observations().replace("85,", "95,")) as client:
        repeated = p.issue(session, client)
    assert repeated["issued"] == 0 and repeated["existing"] == 2
    assert p.scorecard(session)["pending"] == 2

    calls = []
    # A second object for the same IrwinID is one report. Missing initial coordinates use geometry.
    fallback = report(3, "B", lat=None, lon=None)
    fallback["geometry"] = {"x": -122.29, "y": 40.51}
    distant = report(4, "C", lat=35.5, lon=-116)
    payload = {"features": [report(), report(2), fallback, distant]}
    with wfigs(payload, requests=calls) as client:
        clock(monkeypatch, "2027-07-23T06:59")
        assert p.verify(session, client)["verified"] == 0 and not calls
        clock(monkeypatch, "2027-07-23T07:00")
        assert p.verify(session, client) == {"verified": 2, "pending_errors": {}}
        session.commit()
        assert p.verify(session, client)["verified"] == 0 and len(calls) == 2
    assert rows[0].probability == original
    assert [r.reports for r in rows] == [2, 0]
    assert rows[0].outcome_sha256 == rows[1].outcome_sha256 and len(rows[0].outcome_sha256) == 64
    assert rows[0].verified_utc == datetime(2027, 7, 23, 7)
    card = p.scorecard(session)
    assert card["issued"] == card["scored"] == 2 and card["pending"] == 0
    assert card["first_target"] == card["last_target"] == TARGET.isoformat()
    (metrics,) = card["metrics"]
    assert metrics["model_sha256"] == rows[0].model_sha256
    assert metrics["event_days"] == 1 and metrics["observed_rate"] == 0.5
    loss = ((1 - original) ** 2 + rows[1].probability ** 2) / 2
    base = ((1 - rows[0].baseline_probability) ** 2 + rows[1].baseline_probability ** 2) / 2
    assert metrics["brier"] == pytest.approx(loss)
    assert metrics["baseline_brier"] == pytest.approx(base)
    assert metrics["skill"] == pytest.approx(1 - loss / base)


@pytest.mark.parametrize("bad", ["", "85,M,10,0.01", "85,25,NaN,0.01", "85,25,10,-1", "150,20,10,0"])
def test_gap_or_invalid_observation_resets_moisture_history(session, monkeypatch, bad):
    clock(monkeypatch, "2027-07-14T19:00")
    middle = f"RDD,{END - 10 * DAY},{bad}\n" if bad else ""
    body = observations(days=10) + middle + observations(end=END - 11 * DAY)
    with iem(body) as client:
        result = p.issue(session, client)
    assert "11 consecutive" in result["skipped"]["KRDD"]
    assert result["issued"] == p.scorecard(session)["issued"] == 0


@pytest.mark.parametrize("body", ["", observations() * 2, "RDD,2027-07-14,85,25,10,0\n"])
def test_empty_duplicate_or_future_only_weather_fails_closed(session, monkeypatch, body):
    clock(monkeypatch, "2027-07-14T19:00")
    with iem(body) as client, pytest.raises(ValueError):
        p.issue(session, client)
    assert p.scorecard(session)["issued"] == 0


def test_issuance_cannot_cross_local_midnight(session, monkeypatch):
    ticks = iter([datetime(2027, 7, 15, h, 59, tzinfo=timezone.utc) for h in (6, 7)])
    monkeypatch.setattr(p, "_now", lambda: next(ticks))
    with iem(observations()) as client, pytest.raises(ValueError, match="Pacific date"):
        p.issue(session, client)
    assert p.scorecard(session)["issued"] == 0


def test_december_target_is_outside_model_season(session, monkeypatch):
    clock(monkeypatch, "2027-12-01T06:30")
    with httpx.Client(transport=httpx.MockTransport(lambda request: pytest.fail("unexpected request"))) as client:
        result = p.issue(session, client)
    assert result["target"] == "2027-12-01" and result["issued"] == 0
    assert "December" in result["reason"]


@pytest.mark.parametrize(
    "day,start,end",
    [
        (date(2027, 3, 14), "2027-03-14 08:00:00", "2027-03-15 07:00:00"),
        (date(2027, 11, 7), "2027-11-07 07:00:00", "2027-11-08 08:00:00"),
    ],
)
def test_wfigs_follows_dst_and_uses_half_open_interval(day, start, end):
    calls = []
    with wfigs({"features": []}, requests=calls) as client:
        counts, _ = p._counts(client, day, {})
    assert not counts and len(calls) == 2
    for request in calls:
        where = request.url.params["where"]
        assert f">= TIMESTAMP '{start}'" in where and f"< TIMESTAMP '{end}'" in where


@pytest.mark.parametrize(
    "payload,count",
    [
        ({"features": [], "exceededTransferLimit": True}, 0),
        ({"features": []}, 1),
        ({"features": {}}, 0),
        ({"features": []}, False),
        ({"features": [], "error": {"code": 500}}, 0),
        ({"features": [report(), report()]}, 2),
        ({"features": [report(day=TARGET - DAY)]}, 1),
        ({"features": [report(lat=None, lon=None)]}, 1),
        ({"features": [report(lat=0, lon=0)]}, 1),
        ({"features": [{**report(lat=None, lon=None), "geometry": ["bad"]}]}, 1),
        ({"features": [{}]}, 1),
    ],
)
def test_invalid_reports_stay_pending_and_can_be_retried(session, monkeypatch, payload, count):
    session.add(pending_forecast())
    session.commit()
    clock(monkeypatch, "2027-07-24T19:00")
    with wfigs(payload, count) as client:
        result = p.verify(session, client)
    assert result["verified"] == 0 and TARGET.isoformat() in result["pending_errors"]
    row = session.scalar(select(Forecast))
    assert row.reports is row.verified_utc is row.outcome_sha256 is None
    assert p.scorecard(session)["metrics"] == []
    with wfigs({"features": []}) as client:
        assert p.verify(session, client)["verified"] == 1
    assert row.reports == 0


def test_verification_skips_failed_days_and_changed_networks(session, monkeypatch):
    clock(monkeypatch, "2027-07-28T22:00")
    failed = pending_forecast(target=TARGET - DAY)
    changed = pending_forecast(station="KSAN")
    changed.network_sha256 = "f" * 64
    good = pending_forecast()
    session.add_all([failed, changed, good])
    session.commit()

    def get(request):
        params = request.url.params
        if "2027-07-14" in params["where"]:
            return httpx.Response(503)
        return httpx.Response(200, json={"count": 1} if "returnCountOnly" in params else {"features": [report()]})

    with httpx.Client(transport=httpx.MockTransport(get)) as client:
        result = p.verify(session, client)
    assert result["verified"] == 1
    assert set(result["pending_errors"]) == {"2027-07-14", "2027-07-15"}
    assert failed.reports is changed.reports is None and good.reports == 1
    assert p.scorecard(session)["pending"] == 2


def test_separate_models_and_zero_reference_loss(session):
    regular = pending_forecast()
    regular.reports = 3
    other = pending_forecast(station="KSAN", model="b" * 64)
    other.reports = 0
    regular.verified_utc = other.verified_utc = datetime(2027, 7, 23, 7)
    other.baseline_probability = 0
    session.add_all([regular, other])
    session.commit()
    groups = {stats["model_sha256"]: stats for stats in p.scorecard(session)["metrics"]}
    assert set(groups) == {regular.model_sha256, other.model_sha256}
    assert groups[regular.model_sha256]["brier"] == 0.75**2
    assert groups[other.model_sha256]["brier"] == 0.25**2
    assert groups[other.model_sha256]["skill"] is None


@pytest.mark.parametrize(
    "issued,verified",
    [
        (datetime(2027, 7, 14, 6, 59), datetime(2027, 7, 23, 7)),  # Two local dates early.
        (datetime(2027, 7, 15, 7), datetime(2027, 7, 23, 7)),  # Midnight on target day.
        (datetime(2027, 7, 17, 9), datetime(2027, 7, 23, 7)),  # Outcome already discoverable.
        (datetime(2027, 7, 15, 6, 59), datetime(2027, 7, 23, 6, 59)),  # Verification one minute early.
        (datetime(2027, 7, 15, 6, 59), None),  # Outcome without a recorded verification time.
    ],
)
def test_both_scorecards_reject_invalid_timestamps_without_modifying_records(session, issued, verified):
    row = pending_forecast()
    row.inputs_json = json.dumps({"calibration": {"method": p.calibration.METHOD, "probability": 0.8}})
    row.reports = 1
    row.issued_utc = issued
    row.verified_utc = verified
    session.add(row)
    session.commit()
    card = p.scorecard(session)
    assert card["excluded_timing"] == 1
    assert card["issued"] == card["pending"] == card["scored"] == 0
    assert card["first_target"] is card["last_target"] is None
    assert card["metrics"] == []
    assert card["experimental_calibration"]["issued"] == 0
    assert card["experimental_calibration"]["groups"] == []
    assert row.reports == 1 and row.issued_utc == issued and row.verified_utc == verified


def test_scorecard_excludes_late_pending_issuance_but_keeps_eligible_records(session):
    valid = pending_forecast()
    valid.issued_utc = datetime(2027, 7, 15, 6, 59)
    valid.reports = 0
    valid.verified_utc = datetime(2027, 7, 23, 7)
    pending = pending_forecast("KSAN")
    late = pending_forecast(target=TARGET - DAY)
    late.issued_utc = datetime(2027, 7, 15, 12)
    session.add_all([valid, pending, late])
    session.commit()
    card = p.scorecard(session)
    assert card["issued"] == 2 and card["scored"] == card["pending"] == 1
    assert card["excluded_timing"] == 1
    assert card["first_target"] == card["last_target"] == TARGET.isoformat()
    assert card["metrics"][0]["n"] == 1 and card["metrics"][0]["event_days"] == 0


def test_station_metrics_recover_published_holdout():
    result = p.station_skill()
    summary = p.occurrence.get_occurrence_summary()
    stations = result["stations"]
    assert result["excluded"] == ["KEKA"]
    assert result["start"] == summary["holdout_start"] and result["end"] == summary["holdout_end"]
    assert {s["station_id"] for s in stations} == {s["station_id"] for s in summary["stations"]}
    n = sum(s["n"] for s in stations)
    assert n == summary["metrics"]["n"]
    assert sum(s["event_days"] for s in stations) == summary["metrics"]["event_days"]
    for field, reference in [("brier", "metrics"), ("baseline_brier", "baseline")]:
        loss = sum(s[field] * s["n"] for s in stations) / n
        assert loss == pytest.approx(summary[reference]["brier"], abs=1e-6)
    for station in stations:
        assert station["skill"] == pytest.approx(1 - station["brier"] / station["baseline_brier"])
