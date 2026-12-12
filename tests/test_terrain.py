"""The 3D view exposes the mapped cells without solver fallback values."""

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.terrain import router
from src.data_ingestion.landscape import load_landscape

app = FastAPI()
app.include_router(router)
client = TestClient(app)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    for name in ("DEM", "FBFM40", "EVT"):
        monkeypatch.delenv(f"LANDSCAPE_{name}_PATH", raising=False)


@pytest.mark.parametrize("lat,lon,year", [(34.1408, -118.8062, 2025), (39.8103, -121.4358, 2016)])
def test_terrain_matches_archived_input_grid(lat, lon, year):
    tile = client.get(f"/{lat}/{lon}?year={year}").json()
    grid = load_landscape(lat, lon, 120, 32, year=year)
    assert tile["dimension"] == 65 and tile["cell_size_m"] == 120
    assert tile["status"] == "available" and "archived" in tile["elevation_source"]
    assert tile["year"] == year and str(year) in tile["fuel_source"]
    assert tile["elevation_m"] == np.round(grid.elevation_m.ravel(), 1).tolist()
    assert [tile["fuel_classes"][i] for i in tile["fuel"]] == grid.vegetation.ravel().tolist()


def test_missing_terrain_never_uses_synthetic_values():
    tile = client.get("/39.8103/-121.4358").json()  # No 2025 archive at the Camp Fire.
    assert tile["status"] == "unavailable"
    assert tile["fuel"] == tile["elevation_m"] == [None] * 65**2
    assert tile["fuel_classes"] == []
    assert client.get("/40/-121?year=2014").status_code == 422
    assert client.get("/45/-121").status_code == 422


def test_partial_grid_preserves_zero_elevations_and_distinct_fuel_gaps(monkeypatch):
    from src.data_ingestion.landscape import LandscapeGrid

    heights = np.full((65, 65), np.nan)
    heights[0, :2] = [-36.25, 0]
    classes = np.full((65, 65), None, dtype=object)
    classes[0, 1:3] = ["nonburnable", "chaparral"]
    grid = LandscapeGrid(heights, classes, {"status": "partial"})
    monkeypatch.setattr("src.api.routes.terrain.load_landscape", lambda *args, **kwargs: grid)
    tile = client.get("/36/-117").json()
    assert tile["status"] == "partial"
    assert tile["elevation_m"][:4] == [-36.2, 0, None, None]
    assert tile["fuel"][:4] == [None, 1, 0, None]
    assert tile["fuel_classes"] == ["chaparral", "nonburnable"]
