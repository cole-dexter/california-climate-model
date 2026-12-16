"""Synthetic invariants for the isolated front and water routing interfaces."""

import json
from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.climate.models import GeographicPoint
from src.climate.validation_policy import independent_review
from src.data_ingestion import front_inputs
from src.data_ingestion.landscape import LandscapeGrid
from src.fire_risk import front
from src.fire_risk.growth import buffer_to_area, features

point = GeographicPoint(39.8103, -121.4358)
forcing = dict(east=12, north=0, temperature=32, humidity=15)
timeline = [
    dict(
        timestamp=f"2018-11-08T{h:02}:00:00-08:00",
        temperature_c=t,
        humidity_pct=22,
        wind_speed_ms=12,
        wind_direction_deg=270,
        precipitation_mm_hr=p,
    )
    for h, t, p in [(7, -2, 3), (8, 23, 25), (9, 28, 0)]
]


def test_monotonicity_parity_and_batch():
    rng = np.random.default_rng(8)
    a = rng.normal(size=(13, 13))
    field = np.ones_like(a) * 0.0003
    x, y = rng.normal(0, 0.001, size=(2, 13, 13))
    slow = front.advance(a, field, x, y, 900, native=False)
    assert np.all(slow <= a)
    np.testing.assert_allclose(front.advance(a, field, x, y, 900), slow, atol=1e-12)
    batched = front.advance_ensemble(*[np.stack([d, d]) for d in [a, field, x, y]], 900)
    np.testing.assert_allclose(batched[0], slow)
    with pytest.raises(ValueError):
        front.advance_ensemble(batched, batched, -batched, x, 900)


def test_fuel_break_and_multiple_sources():
    n = 25
    grid = LandscapeGrid(np.zeros((n, n)), np.full((n, n), "grassland", object), {})
    mask = np.zeros((n, n), bool)
    mask[:, 14] = True
    arr, h = front.spread(point, grid, 120, [forcing] * 3, barriers=mask)
    assert np.isinf(arr[:, 14:]).all()
    assert h[-1]["cells"] >= h[0]["cells"] > 1
    grid.vegetation[mask] = "nonburnable"
    arr, _ = front.spread(point, grid, 120, [forcing], urban=mask)
    assert np.isinf(arr[mask]).all()
    starts = np.zeros_like(mask)
    starts[12, [12, 20]] = True
    arr, _ = front.spread(point, grid, 120, [forcing], barriers=mask, starts=starts)
    assert (arr == 0).sum() == 2
    with pytest.raises(ValueError):
        front.spread(point, grid, 120, [forcing], barriers=starts)
    with pytest.raises(ValueError):
        front.spread(point, grid, 120, [dict(forcing, east=np.nan)])


def test_transport_direction():
    y, x = np.indices((31, 31))
    phi = np.hypot(x - 15, y - 15) - 0.5
    z = np.zeros_like(phi)
    r = front.advance(phi, z, z + 0.002, z, 2000)
    assert (r[:, 16:] <= 0).any() and (r[:, :15] > 0).all()


def test_terrain_and_water_api(monkeypatch, tmp_path):
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    monkeypatch.setenv("CLIMATE_FRONT_DIR", str(tmp_path))
    url = "/api/v1/terrain/"
    q = dict(latitude=39.8103, longitude=-121.4358, timeline=timeline)
    c = TestClient(app)
    result = c.post(url + "front", json=dict(q, year=2016, spotting=True, members=5)).json()
    counts = np.asarray(result["counts"])
    for h, row in enumerate(result["history"]):
        assert row["min_cells"] <= row["median_cells"] <= row["max_cells"]
        assert row["min_cells"] <= counts[h].sum() / 5 <= row["max_cells"]
        assert 0 <= row["edge_members"] <= 5
        assert bool(row["edge_members"]) == bool(
            counts[h].reshape(65, 65)[[0, -1]].any() or counts[h].reshape(65, 65)[:, [0, -1]].any()
        )
    assert counts.shape == (3, 4225) and counts.max() == 5 and (np.diff(counts, axis=0) >= 0).all()
    assert c.post(url + "front", json=dict(q, year=2016, spatial=True)).status_code == 422
    assert c.post(url + "front", json=dict(q, timeline=timeline[::2])).status_code == 422
    basin = dict(
        q,
        storage_mm=100,
        area_km2=1,
        travel_h=3,
        environment={"snow_water_equivalent_mm": 0, "soil_saturation_pct": 95},
    )
    data = c.post(url + "basin", json=basin).json()["series"]
    assert data[0]["snow_mm"] == 3 and data[1]["melt_mm"] > 0
    last = data[-1]
    assert data[1]["rain_on_snow_mm"] == 25
    assert last["peak_cms"] == max(r["discharge_cms"] for r in data)
    assert last["cumulative_m3"] == pytest.approx(sum(r["routed_mm"] for r in data) * 1000)
    total = (
        sum(r["routed_mm"] + r["evaporation_mm"] for r in data)
        + last["stored_runoff_mm"]
        + last["snow_mm"]
        + last["soil_mm"]
    )
    assert total == pytest.approx(95 + 28)
    assert c.post(url + "basin", json=dict(basin, environment={})).status_code == 422


def test_registration_age_and_lead(tmp_path, monkeypatch):
    from src.climate.hazards import HazardHour

    rows = [HazardHour(**r) for r in timeline]
    monkeypatch.setenv("CLIMATE_FRONT_DIR", str(tmp_path))
    fields = {
        k: np.broadcast_to(np.arange(1, 7)[:, None, None], (6, 3, 3))
        for k in ["east", "north", "temperature", "humidity"]
    }
    np.savez(tmp_path / "forecast.npz", cycle="2018-11-08T12:00:00Z", lat=34.0, lon=-117.0, cell=120, **fields)
    series, _ = front_inputs.weather_fields(rows, 34, -117, 3, 120, True)
    assert [f["east"][0, 0] for f in series] == [3, 4, 5]
    with pytest.raises(ValueError):
        front_inputs.weather_fields(rows, 35, -117, 3, 120, True)
    (tmp_path / "surfaces.json").write_text(json.dumps({"stress": "2018-11-10T00:00:00Z"}))
    with pytest.raises(ValueError):
        front_inputs.surfaces(34, -117, 3, 120, datetime(2018, 11, 8, tzinfo=timezone.utc))


def test_growth_and_independence():
    a = np.zeros((9, 9), bool)
    a[4, 4] = 1
    b = buffer_to_area(a, 5)
    assert b.sum() == 5 and b[4, 4]
    assert features(a, b, 6, 9, 7, 10, 20)[2] == 0.8
    sample = [dict(event_id=str(i), candidate=0.1, current=0.2, baseline=0.3) for i in range(30)]
    assert independent_review([], sample[:10])["status"] == "hold"
    assert independent_review([], sample)["status"] == "eligible_for_review"
    with pytest.raises(ValueError):
        independent_review(["1"], sample)
    with pytest.raises(ValueError):
        independent_review([], sample * 2)
    assert independent_review([], [dict(row, baseline=0.05) for row in sample])["status"] == "hold"


def test_normalized_vegetation_condition():
    from scripts.vegetation_condition import stress

    values = stress(np.array([0.3, 0.8, np.nan, 0.4]), np.array([0.1, 0.2, 0.1, 0.4]), np.array([0.5, 0.7, 0.7, 0.4]))
    np.testing.assert_allclose(values[:2], [0.5, 0])
    assert np.isnan(values[2:]).all()


def test_extension_follows_moving_edge():
    from src.fire_risk.growth import local_extension

    a = np.zeros((13, 13), bool)
    a[3:8, 3:5] = True
    b = a.copy()
    b[3:8, 5:7] = True
    y = local_extension(a, b, 6, 6)
    assert y[5, 8] and not y[5, 2] and not y[5, 9]
    assert np.array_equal(local_extension(a, a, 6, 6), a)
    assert np.array_equal(local_extension(a, b, 6, 6, cells=5), b)


def test_fractional_growth_mass_and_direction():
    from src.fire_risk.growth import fractional_growth

    a = np.zeros((11, 11), bool)
    a[5, 5] = True
    b = a.copy()
    b[5, 6] = True
    ring = fractional_growth(a, 1.5)
    assert ring[5, 4] == ring[4, 5] == 0.125
    directed = fractional_growth(b, 2.5, before=a, elapsed=3, horizon=3)
    assert directed[5, 7] > directed[5, 4]
    for target in [0, 2, 2.01, 6, 91.5, 200]:
        f = fractional_growth(b, target, before=a, elapsed=2, horizon=8)
        assert f.sum() == pytest.approx(np.clip(target, 2, b.size))
        assert np.all(f[b] == 1) and f.min() >= 0 and f.max() <= 1
    with pytest.raises(ValueError):
        fractional_growth(b, 2.2, before=a, elapsed=0, horizon=3)


def test_threshold_retention():
    from src.climate.hazard_skill import correct_ensemble

    x = [9, 12.7, 25, 1, 0, 4, 3]
    training = [(x, [2, 0])] * 100
    assert (correct_ensemble(training, [x])[0] < x[:2]).all()
    np.testing.assert_equal(correct_ensemble(training, [x], retain_exceedances=True)[0], x[:2])


@pytest.mark.skipif(front.advance_batch is None, reason="Requires rebuilt native batch extension")
def test_native_transport_batch():
    rng = np.random.default_rng(598)
    inputs = [rng.normal(size=(5, 17, 17)), rng.uniform(0, 0.001, (5, 17, 17)), *rng.normal(0, 0.003, (2, 5, 17, 17))]
    expected = front.advance_ensemble(*inputs, 900)
    np.testing.assert_allclose(front.advance_ensemble(*inputs, 900, native=True), expected, atol=1e-12)
    with pytest.raises(ValueError):
        front.advance_batch(b"", b"", b"", b"", 3, 1.0, 1)
    with pytest.raises(ValueError):
        front.advance_batch(*(a.tobytes() for a in inputs), 17, 10000.0, 1)
