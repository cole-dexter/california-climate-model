"""Conditional spread does not promise safety, even outside the modeled domain."""

from unittest.mock import Mock
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.fire_risk import local_exposure as le
from src.api.routes import local
from src.data_ingestion import blend

ORIGIN = (39.8103, -121.4358)
AREA = (39.791, -121.477)


def test_hypothetical_surface_aligned_and_lookups_stay_on_disk(monkeypatch):
    monkeypatch.setattr(blend, "read_cycle", Mock(side_effect=AssertionError("network")))
    d = le.domain(*ORIGIN)
    x, y = le.local.tile_xy(*ORIGIN)[1:]
    assert np.hypot(x - d.x, y - d.y) < 177
    assert d.grid.vegetation.shape == (101, 101)
    assert d.grid.vegetation[50, 50] == "coniferous_forest"
    assert d.point.elevation == 570
    assert d.target(d.x, d.y)[50, 50] and d.target(d.x + 1000, d.y)[50, 54]
    assert not d.in_range(d.x + 12000, d.y)
    assert le.scenario(*ORIGIN, *ORIGIN)["status"] == "overlapping_origin"
    assert le.scenario(34.235, -118.701, *ORIGIN)["status"] == "outside_domain"
    assert le.scenario(39, -115, *ORIGIN)["status"] == "outside_mask"


def test_censor_crossings_after_domain_exit():
    target = np.array([[True, False]])
    a = np.array([[250.0, 100.0]])
    b = np.array([[np.inf, 500.0]])
    runs = [(a, np.inf), (a, 100.0), (b, 200.0), (b, np.inf)]
    out = le.summarize(runs, target, 3600)
    assert out == dict(reached=1, unresolved=2, not_reached_in_window=1, fraction_low=0.25, fraction_high=0.75)
    assert le.summarize(runs, target, 200)["reached"] == 0
    with pytest.raises(ValueError):
        le.summarize(runs, target, 86400)


def test_same_bulletin_lead_bound_and_wind():
    data = np.array([[80, 45, 10, 20, 9, 0, 0, 0]] * 17, dtype=np.int16).T
    result = le.forcing(data, 42)
    assert len(result) == 6 and result[0]["east"] == pytest.approx(-5.14444)
    assert abs(result[0]["north"]) < 0.00001 and 0 < result[0]["humidity"] < 100
    with pytest.raises(ValueError):
        le.forcing(data, 43)


def test_disconnected_missing_and_concurrent(monkeypatch):
    monkeypatch.setattr(le, "_weather", Mock(side_effect=TimeoutError("private details")))
    assert le.scenario(*AREA, *ORIGIN)["status"] == "inputs_unavailable"
    with le.LOCK:
        assert le.scenario(*AREA, *ORIGIN)["status"] == "busy"


def test_reproducible_bounded_spread(monkeypatch):
    forecast = [dict(east=-3, north=-4, temperature=23, humidity=28, rain=0)] * 6
    monkeypatch.setattr(le, "_weather", lambda d: (forecast, dict(station="test")))
    monkeypatch.setattr(le, "MEMBERS", 2)
    result = le.scenario(*AREA, *ORIGIN)
    assert result == le.scenario(*AREA, *ORIGIN)
    assert result["members"] == 2 and result["status"] == "modeled" and not result["notifications"]
    hits = [row["reached"] for row in result["results"]]
    assert hits == sorted(hits)
    assert all(r["reached"] + r["unresolved"] + r["not_reached_in_window"] == 2 for r in result["results"])


def test_private_cell_to_coordinate_and_explicit_check(monkeypatch):
    client = TestClient(app)

    def predict(lat, lon, a, b):
        assert (lat, lon) == AREA
        i, x, y = le.local.model().locate(a, b)
        return {"status": "modeled", "column": int(x), "row": int(y)}

    monkeypatch.setattr(local, "scenario", predict)
    data = dict(latitude=AREA[0], longitude=AREA[1])
    base = "/api/v1/local/"
    assert client.post(base + "scenario", json=data).status_code == 422
    grid = {**data, "row": 2, "column": 5}
    assert client.post(base + "scenario", json=grid).json() == dict(status="modeled", row=2, column=5)
    assert client.post(base + "scenario", json={**grid, "origin_longitude": -118}).status_code == 422
    check = Mock(
        return_value=dict(
            feeds={},
            evaluated_at="test",
            current_weather={},
            air_quality={},
            coverage_complete=False,
            nws_current=[],
            nws_upcoming=[],
            address="confidential",
        )
    )
    monkeypatch.setattr(local, "evaluate_monitored_address", check)
    assert client.post(base + "conditions", json={**data, "send_notifications": True}).status_code == 422
    res = client.post(base + "conditions", json=data)
    assert "confidential" not in res.text and "no-store" in res.headers["cache-control"]
    assert check.call_args.kwargs["send_notifications"] is False
