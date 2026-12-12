"""Mapped fire rasters retain measured cells, uncertainty and orientation across engines."""

from types import SimpleNamespace

import numpy as np
import pytest

from src.climate import geography
from src.climate.models import GeographicPoint
from src.data_ingestion import landscape
from src.fire_risk import grid_spread as spread

native = pytest.mark.skipif(not hasattr(spread._rust_core, "prepare_raster"), reason="Optional 2.8 raster extension")


@pytest.mark.parametrize("native_requested", [False, pytest.param(True, marks=native)])
def test_exact_fbfm40_classes_and_missing_values(monkeypatch, native_requested):
    if not native_requested:
        monkeypatch.setattr(landscape, "_native_classify", None)
    # Include every code, fractional/sentinel values, non-contiguous input and swapped byte order.
    values = np.array([*range(256), 91.1, -98, 358, 142.5, np.nan, np.inf, -np.inf, -9999], dtype=">f8")
    codes = values.reshape(24, 11)[::-1, ::-1]
    before = codes.copy()
    expected = np.full(codes.shape, None, dtype=object)
    for family, ids in landscape._FUEL_FAMILIES.items():
        expected[np.isin(codes, ids)] = family
    np.testing.assert_array_equal(landscape._classify_fuels(codes), expected)
    np.testing.assert_array_equal(codes, before)


def _partial_grid(n):
    rng = np.random.default_rng(312)
    z = rng.choice([np.nan, -86, 0, 179, 180, 350, 600, 950, 1199, 1200, 1600, 2900], (n, n)).astype(float)
    v = rng.choice([None, None, *spread._FUEL_IDS], size=(n, n))
    z[:3, :3] = [[0, np.nan, 10], [1500, np.inf, np.nan], [-85, 122, 2300]]
    v[:3, :3] = [[None, "nonburnable", "grassland"], [None, None, "agricultural"], ["chaparral", None, None]]
    z[n // 2, n // 2] = 391
    return landscape.LandscapeGrid(z, v, {"status": "partial"})


@native
@pytest.mark.parametrize("lat,lon", [(37, -118), (41, -122), (35, -117), (37, -122), (33, -118), (39, -121)])
def test_partial_rasters_match_pure_python(monkeypatch, lat, lon):
    point = GeographicPoint(lat, lon, 4321)
    tile = _partial_grid(33)
    saved_z, saved_fuels = tile.elevation_m.copy(), tile.vegetation.copy()
    # Compute the reference without even the individual Rust elevation calls.
    monkeypatch.setattr(geography, "_rust_core", None)
    py = spread._prepare_grid(point, 16, 120, False, tile)
    rs = spread._prepare_grid(point, 16, 120, True, tile)
    np.testing.assert_allclose(py.elevation, rs.elevation, atol=1e-9, rtol=0)
    np.testing.assert_array_equal(py.vegetation, rs.vegetation)
    assert rs.elevation[0, 0] == 0 and rs.vegetation[0, 1] == spread._NONBURNABLE
    assert rs.point.elevation == 391 and point.elevation == 4321
    assert rs.vegetation.flags.writeable
    spread._apply_breaks(rs, [(point, 480)])
    np.testing.assert_array_equal(saved_z, tile.elevation_m)
    np.testing.assert_array_equal(saved_fuels, tile.vegetation)
    assert tile.metadata == {"status": "partial"}


@native
def test_native_preserves_caller_edits_and_can_force_analytical_grid():
    point = GeographicPoint(38, -120, 100)
    assert spread._prepare_grid(point, 8, 150, True, None).native_landscape() is None
    forced = spread._prepare_grid(point, 8, 150, True, None, force_grid=True)
    py = spread._prepare_grid(point, 8, 150, False, None)
    np.testing.assert_array_equal(forced.vegetation, py.vegetation)
    np.testing.assert_allclose(forced.elevation, py.elevation)
    tile = _partial_grid(17)
    tile.vegetation[8, 8] = "nonburnable"
    grid = spread._prepare_grid(point, 8, 150, True, tile)
    z, ids = grid.native_landscape()
    assert isinstance(z, bytes) and len(z) == 17 * 17 * 8
    assert isinstance(ids, bytes) and ids[8 * 17 + 8] == spread._NONBURNABLE
    np.testing.assert_array_equal(np.frombuffer(z, dtype=np.float64), grid.elevation.flatten())
    tile.vegetation[8, 8] = "chaparral"
    edited = spread._prepare_grid(point, 8, 150, True, tile)
    assert edited.vegetation[8, 8] == spread._FUEL_IDS["chaparral"]


def test_previous_wheel_keeps_list_input_and_dimensions_checked(monkeypatch):
    monkeypatch.setattr(spread, "_rust_core", SimpleNamespace())
    point = GeographicPoint(38, -120, 20)
    z, ids = spread._prepare_grid(point, 8, 150, True, _partial_grid(17)).native_landscape()
    assert isinstance(z, list) and isinstance(ids, list)
    with pytest.raises(ValueError, match="dimensions"):
        spread._prepare_grid(point, 8, 150, True, _partial_grid(19))


@native
def test_bad_buffers_are_rejected_before_computation():
    kernel = spread._rust_core
    axis = [34.0, 33.0, 32.0]
    for lat, lon, z, v in [
        (axis, axis, bytes(71), bytes(9)),
        (axis, axis, bytes(72), bytes(8)),
        (axis, axis, bytes(72), bytes([7]) * 9),
        ([np.nan, 33.0, 32.0], axis, bytes(72), bytes(9)),
        (axis, axis[:2], bytes(72), bytes(9)),
        (axis[:2], axis[:2], bytes(32), bytes(4)),
        ([0.0] * 203, [0.0] * 203, bytes(203**2 * 8), bytes(203**2)),
    ]:
        with pytest.raises(ValueError):
            kernel.prepare_raster(lat, lon, z, v)
    for codes, lookup in [(bytes(7), bytes(256)), (bytes(8), bytes(255)), (bytes(8), bytes([99]) * 256)]:
        with pytest.raises(ValueError):
            kernel.classify_fuels(codes, lookup)
