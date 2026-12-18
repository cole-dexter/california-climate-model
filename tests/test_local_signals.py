"""Live observations must retain their own sensor, clock, proximity and failure state."""

from datetime import datetime, timezone, timedelta

from fastapi.testclient import TestClient

from src.api.main import app
from src.data_ingestion import local_signals as ls

NOW = datetime(2026, 8, 9, 14, tzinfo=timezone.utc)
LAT, LON = 39.7, -121.6


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


def viirs(minutes=10, lat=LAT):
    return dict(
        retrieved_at=ago(1), rows=[dict(lat=lat, lon=LON, observed_at=ago(minutes), confidence="nominal", frp_mw=14)]
    )


def goes(minutes=8):
    return dict(
        retrieved_at=ago(1),
        end=ago(minutes),
        published=ago(minutes - 1),
        rows=[dict(latitude=LAT, longitude=LON, observed_at=ago(minutes), values={"fire_mask": 10})],
    )


def incident(minutes=50, name="Test"):
    return dict(
        retrieved_at=ago(1),
        rows=[
            dict(
                name=name,
                latitude=LAT,
                longitude=LON,
                discovery_timestamp_ms=(NOW - timedelta(minutes=minutes)).timestamp() * 1000,
                incident_id="f1",
            )
        ],
    )


def run(**sources):
    return ls.combine(LAT, LON, 40, sources, NOW)


def test_keep_independent_source_counts_and_separate_report():
    source = viirs()
    source["rows"] *= 100
    value = run(
        goes=[goes(), goes(14)], N20=[source], N21=[viirs(21)], N=[viirs(22)], calfire=[incident()], nifc=[incident()]
    )
    assert value["status"] == "received" and not value["notifications"]
    (hit,) = value["signals"]
    assert hit["support"] == "multiple_satellites"
    assert hit["pixels"] == 5 and len(hit["examples"]) == 4
    assert len(value["reports"]) == 1 and hit["nearby_report"]["distance_km"] == 0
    assert value["sources"]["nifc"]["matches"] == 1


def test_heat_never_inherits_candidate_status_or_claims_independence():
    result = run(goes=[goes(), goes(13)], nifc=[incident(6000)])
    assert result["status"] == "partial" and result["older_candidates"] == 1
    assert result["reports"] == []
    assert result["signals"][0]["support"] == "repeated"
    assert result["signals"][0]["nearby_report"] is None
    assert run(goes=[goes(), goes()])["signals"][0]["support"] == "single_scan"


def test_anchor_bound_stops_chains_of_unrelated_heat():
    value = run(N20=[viirs(3), viirs(4, LAT + 0.015), viirs(5, LAT + 0.030), viirs(150)])
    assert sorted(g["pixels"] for g in value["signals"]) == [1, 1, 2]
    assert all(g["support"] == "single_scan" for g in value["signals"])


def test_stale_empty_or_future_no_clear():
    assert run()["status"] == "unavailable"
    result = run(goes=[goes(36), goes(1)], N20=[viirs(750)], N21=[viirs(-3)], N=[dict(viirs(), retrieved_at=ago(63))])
    assert result["status"] == "partial" and not result["signals"]
    assert result["sources"]["N20"]["status"] == "no_recent_sample"
    assert result["sources"]["N"]["status"] == "unavailable"
    assert result["sources"]["goes"]["status"] == "unavailable"


def test_timeout_recovery_no_coordinates_in_upstream_requests(monkeypatch):
    def fetch(code, bucket):
        assert isinstance(bucket, int)
        if code == "N20":
            return [viirs()]
        if code == "nifc":
            return [incident()]
        raise RuntimeError("location service credentials")

    monkeypatch.setattr(ls, "_get", fetch)
    monkeypatch.setattr(ls, "utcnow", lambda: NOW)
    client = TestClient(app)
    body = dict(latitude=LAT, longitude=LON, radius_km=60)
    response = client.post("/api/v1/local/signals", json=body)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert "credentials" not in response.text
    assert response.json()["signals"][0]["support"] == "single_scan"
    assert response.json()["status"] == "partial"
    assert client.post("/api/v1/local/signals", json={**body, "radius_km": 500}).status_code == 422
