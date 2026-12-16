"""Analytical, fallback and HTTP invariants for optional front solvers."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.climate.models import GeographicPoint
from src.data_ingestion.landscape import LandscapeGrid
from src.fire_risk import ellipse, embers, front
from src.fire_risk.growth import growth_step


@pytest.mark.parametrize("native", [False, True])
def test_uniform_rotation_cap_and_exit(native):
    field = np.full((21, 21), 5.0)
    paths = [
        [10, 10, 100, 0, 8000],
        [10, 10, 100, math.pi / 2, 100],
        [10, 10, 0, 0, 8000],
        [10, 10, 480, 0, 8000],
        [10, 10, 100, math.pi, 200],
    ]
    results = embers.trace(field, field * 0, 100, paths, native=native)
    np.testing.assert_allclose(results[:3], [[10, 14, 7600], [11, 10, 0], [10, 10, 8000]], atol=1e-10)
    assert results[3][1] >= 20.5
    np.testing.assert_allclose(results[4], [10, 8, 0], atol=1e-10)
    np.testing.assert_equal(embers.trace(field * 0, field * 0, 100, paths[:1], native=native), [[10, 10, 8000]])


def test_sheared_wind_midpoint_solution_and_native_parity():
    # x'=4 m/s, y'=.8*x (m/s with x in grid cells). y(100s)=160 m.
    east = np.full((31, 31), 5.0)
    south = np.indices(east.shape)[1] - 10.0
    rows = [[10, 10, 100, 0, 8000]]
    result = embers.trace(east, south, 100, rows)
    np.testing.assert_allclose(result[0][:2], [11.6, 14], atol=1e-10)
    rng = np.random.default_rng(51)
    rows = rng.uniform([6, 6, 0, -1, 50], [24, 24, 480, 1, 8000], size=(96, 5))
    expected = embers.trace(east, south, 100, rows, native=False)
    np.testing.assert_allclose(embers.trace(east, south, 100, rows), expected, atol=1e-9, rtol=1e-10)


def test_ember_across_wind_change_delay_barrier_and_collision():
    field = np.full((41, 41), 5.0)
    dry = np.full_like(field, 6.0)
    burn = np.ones_like(field, bool)
    cloud = [embers.Ember(20, 20, 3560, 3660, 0, 0) for _ in range(2)]
    pending, starts, outside = embers.propagate(cloud, 2700, 3600, field, field * 0, 100, burn, burn, dry, True)
    assert len(pending) == 2 and not starts.any() and not outside
    assert pending[0].col == pytest.approx(21.6)
    pending, starts, outside = embers.propagate(pending, 3600, 3700, field * 0, -field, 100, burn, burn, dry, True)
    assert len(pending) == 2 and not starts.any()
    assert pending[0].row == pytest.approx(17.6)
    # Once landed an ember cannot move again. Repeated ignitions count once.
    for blocked in [True, False]:
        burn[18, 22] = not blocked
        cloud, starts, outside = embers.propagate(pending, 3700, 3840, field, field, 100, burn, burn, dry, True)
        assert not cloud and not outside
        assert starts.sum() == int(not blocked) and starts[18, 22] == (not blocked)


def test_invalid_embers():
    g = np.ones((3, 3))
    for rows in ([], [[0, 0, 481, 0, 5]], [[0, 0, 12, np.nan, 5]], [[3, 0, 50, 0, 10]], [[0, 0, 1, 0, -1]]):
        with pytest.raises(ValueError):
            embers.trace(g, g, 30, rows)
    if embers.trace_embers:
        with pytest.raises(ValueError):
            embers.trace_embers(b"", b"", 3, 30, [[0.0, 0.0, 1.0, 0.0, 2.0]])
        with pytest.raises(ValueError):
            embers.trace_embers(g.tobytes(), (g * np.nan).tobytes(), 3, 30, [[0.0, 0.0, 1.0, 0.0, 2.0]])


@pytest.mark.parametrize("native", [False, True])
def test_ellipse_flat_wave_exact_rates_and_no_growth_on_zero_velocity(native):
    row, col = np.indices((51, 51))
    z = np.zeros_like(row, float)
    # Center drift 0.002, major radius 0.003, transverse radius 0.0015 cells/s.
    rates = (z + 0.002, z, z + 0.003, z, z, z + 0.0015)
    for phi, speed in [(col, 0.005), (-col, 0.001), (row, 0.0015), (-row, 0.0015)]:
        after = ellipse.advance(phi, *rates, 900, native=native)
        assert after[25, 25] == pytest.approx(phi[25, 25] - 900 * speed)
        assert (after <= phi).all()
    np.testing.assert_equal(ellipse.advance(col, *([z] * 6), 100, native=native), col)


def test_ellipse_variable_fields_match_and_fail_closed():
    rng = np.random.default_rng(234)
    fields = [rng.normal(size=(23, 23)), *rng.normal(0, 0.001, size=(6, 23, 23))]
    ref = ellipse.advance(*fields, 900, native=False)
    np.testing.assert_allclose(ellipse.advance(*fields, 900), ref, atol=1e-10)
    with pytest.raises(ValueError):
        ellipse.advance(fields[0] * np.nan, *fields[1:], 900)
    with pytest.raises(ValueError):
        ellipse.advance(*fields, 0)
    if ellipse.advance_ellipse:
        with pytest.raises(ValueError):
            ellipse.advance_ellipse(b"", 3, 0.2, 1)
        with pytest.raises(ValueError):
            ellipse.advance_ellipse(np.stack(fields).tobytes(), 23, 1e5, 1)


def test_support_advance_handles_growth_ties_and_infill():
    a = np.zeros((9, 9), bool)
    a[4, 4] = True
    b = a.copy()
    b[1, 4] = True
    assert growth_step(a, b, 100) == dict(new_cells=1, growth_ha_h=1, max_advance_m=300, advance_bearing_deg=0)
    b[7, 4] = True
    assert growth_step(a, b, 100)["advance_bearing_deg"] is None
    c = b.copy()
    c[2, 4] = True
    assert growth_step(b, c, 100)["max_advance_m"] == 0
    with pytest.raises(ValueError):
        growth_step(b, a, 100)


def test_front_ensemble_repeatable_and_prefix_uses_no_future_weather():
    n = 41
    grid = LandscapeGrid(np.zeros((n, n)), np.full((n, n), "grassland", object), {})
    wind = dict(east=12, north=0, temperature=35, humidity=10, rain=0)
    settings = dict(spotting=True, wind_following=True, elliptical=True)

    def run(weather, native=True):
        return front.spread(GeographicPoint(37, -120), grid, 120, weather, native=native, **settings)

    a, history = run([wind, dict(wind, north=10)])
    b, first = run([wind])
    c, reference = run([wind], False)
    assert first == history[:1]
    np.testing.assert_equal(a <= 3600, np.isfinite(b))
    np.testing.assert_allclose(c, b, atol=1e-8)
    assert first[0]["cells"] == reference[0]["cells"]
    assert sum(v["new_cells"] for v in history) + 1 == np.isfinite(a).sum()


def test_terrain_reports_threshold_and_nondefault_engines(monkeypatch):
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    q = dict(
        latitude=39.8103,
        longitude=-121.4358,
        year=2016,
        elliptical=True,
        wind_following=True,
        timeline=[
            dict(
                timestamp="2018-11-08T07:00:00-08:00",
                temperature_c=25,
                humidity_pct=12,
                wind_speed_ms=10,
                wind_direction_deg=270,
                precipitation_mm_hr=0,
            )
        ],
    )
    c = TestClient(app)
    url = "/api/v1/terrain/front"
    assert c.post(url, json=q).status_code == 422
    assert c.post(url, json=dict(q, spotting=True, growth_threshold_ha_h=-1)).status_code == 422
    data = c.post(url, json=dict(q, spotting=True, growth_threshold_ha_h=10)).json()
    assert data["surface"] == "ellipse" and data["ember_path"] == "advected"
    r = data["history"][0]
    assert r["growth_ha_h"] == r["median_growth_ha_h"] == (r["cells"] - 1) * 120**2 / 10000
    assert r["threshold_members"] == int(r["growth_ha_h"] >= 10)
