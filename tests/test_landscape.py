"""Local fixtures exercise the terrain archive, reprojection and service protocol offline."""

import httpx
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import transform_bounds

from src.api.main import app
from src.climate.replays import HISTORICAL_EVENTS
from src.data_ingestion import landscape

_client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for product in ("DEM", "FBFM40", "EVT"):
        monkeypatch.delenv(f"LANDSCAPE_{product}_PATH", raising=False)
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "1")
    landscape._band.cache_clear()
    yield
    landscape._band.cache_clear()


@pytest.mark.parametrize(
    "event_id,year", [("camp_fire_2018", 2018), ("woolsey_fire_2018", 2018), ("august_complex_2020", 2020)]
)
def test_observed_perimeters_are_distinct_final_records(event_id, year):
    result = _client.get(f"/api/v1/landscape/perimeter/{event_id}").json()
    assert result["status"] == "available"
    assert result["stage"] == "final"
    assert result["date"].startswith(str(year))
    event = HISTORICAL_EVENTS[event_id]
    for cell, radius in [(120, 32), (150, 28)]:
        grid = landscape.load_landscape(event["latitude"], event["longitude"], cell, radius, year=2016)
        assert grid.metadata["status"] == "available"
        assert grid.metadata["ignition_burnable"] is True
    (feature,) = result["geojson"]["features"]
    assert feature["properties"]["event_id"] == event_id
    assert feature["properties"]["containment_date"] == result["date"]
    assert "CAL FIRE" in feature["properties"]["source"]
    assert feature["geometry"]["type"] == "MultiPolygon"
    for polygon in feature["geometry"]["coordinates"]:
        for ring in polygon:
            assert ring[0] == ring[-1] and len(ring) >= 4
            assert all(-125 < x < -114 and 32 < y < 43 for x, y in ring)


def test_missing_fire_has_no_manufactured_polygon():
    result = _client.get("/api/v1/landscape/perimeter/atmospheric_river_2023").json()
    assert result["status"] == "unavailable"
    assert result["geojson"]["features"] == [] and result["date"] is None


def test_archive_uses_exact_bounds_and_historical_vintage():
    camp = _client.get("/api/v1/landscape/summary/39.8103/-121.4358?year=2016").json()
    assert camp["status"] == "available"
    assert "2016" in camp["fuel_source"] and "archived" in camp["elevation_source"]
    assert camp["dominant_vegetation"] is None
    assert camp["ignition_elevation_m"] == 497.5 and camp["ignition_burnable"] is True
    assert _client.get("/api/v1/landscape/summary/39.80/-121.4358?year=2016").json()["status"] == "unavailable"
    assert _client.get("/api/v1/landscape/summary/39.8103/-121.4358?year=2024").status_code == 422
    malibu = landscape.load_landscape(34.1408, -118.8062, 150, 28)
    assert malibu.vegetation.shape == malibu.elevation_m.shape == (57, 57)
    assert malibu.vegetation[28, 28] == "nonburnable"
    assert malibu.metadata["ignition_burnable"] is False
    assert "Chaparral" in malibu.metadata["dominant_vegetation"]


def test_local_projected_tiles_preserve_nodata_and_nonburnable(monkeypatch, tmp_path):
    bounds = landscape._bounds(38, -120, 120, 3)
    mercator = from_bounds(*transform_bounds("EPSG:4326", "EPSG:3857", *bounds), 3, 3)
    for layer, data in {
        "DEM": [[-9999, 245, 345], [110, 210, 310], [90, 190, 290]],
        "FBFM40": [[-9999, 91, 98], [102, 147, 161], [165, 182, 777]],
    }.items():
        path = tmp_path / f"{layer}.tif"
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            width=3,
            height=3,
            count=1,
            nodata=-9999,
            dtype="int16",
            transform=mercator,
            crs="EPSG:3857",
        ) as dst:
            dst.write(np.array(data, dtype="int16"), 1)
        monkeypatch.setenv(f"LANDSCAPE_{layer}_PATH", str(path))
    grid = landscape.load_landscape(38, -120, 120, 1)
    assert np.isnan(grid.elevation_m[0, 0])
    assert grid.elevation_m[1, 1] == pytest.approx(210, abs=0.01)
    assert grid.vegetation.tolist() == [
        [None, "nonburnable", "nonburnable"],
        ["grassland", "chaparral", "oak_woodland"],
        ["coniferous_forest", "coniferous_forest", None],
    ]
    assert grid.metadata["status"] == "partial"
    assert grid.metadata["fuel_coverage_pct"] == pytest.approx(100 * 7 / 9, abs=0.001)


def test_raw_export_and_cache_independent_provider_failures(monkeypatch):
    monkeypatch.delenv("LANDSCAPE_OFFLINE")
    calls = []

    def mock_export(url, params, timeout):
        calls.append(url)
        request = httpx.Request("GET", url)
        assert params["renderingRule"] == '{"rasterFunction":"None"}'
        assert params["size"] == "17,17" and params["adjustAspectRatio"] == "false"
        if "3DEP" in url:
            assert params["pixelType"] == "F32"
            raise httpx.ReadTimeout("fixture outage")
        assert params["pixelType"] == "S16"
        assert params["interpolation"] == "RSP_NearestNeighbor"
        assert "2016" in url and "FBFM40" in url
        transform = from_bounds(*map(float, params["bbox"].split(",")), 17, 17)
        with MemoryFile() as file:
            with file.open(
                driver="GTiff", width=17, height=17, count=1, dtype="int16", crs="EPSG:4326", transform=transform
            ) as dst:
                dst.write(np.full((17, 17), 102, dtype=np.int16), 1)
            return httpx.Response(200, request=request, content=file.read())

    monkeypatch.setattr(landscape.httpx, "get", mock_export)
    for _ in range(2):
        grid = landscape.load_landscape(37, -120, 90, 8, year=2016)
        assert np.isnan(grid.elevation_m).all() and grid.metadata["elevation_source"] is None
        assert (grid.vegetation == "grassland").all() and grid.metadata["fuel_coverage_pct"] == 100
        assert grid.metadata["status"] == "partial"
    assert sum("FBFM40" in url for url in calls) == 1  # Same grid reused.
    assert sum("3DEP" in url for url in calls) == 2  # Failures are retriable.


def test_bad_remote_result_has_no_coverage(monkeypatch):
    monkeypatch.delenv("LANDSCAPE_OFFLINE")
    monkeypatch.setattr(
        landscape.httpx,
        "get",
        lambda url, **_: httpx.Response(200, json={"error": "NoData"}, request=httpx.Request("GET", url)),
    )
    grid = landscape.load_landscape(37, -120, 150, 8)
    assert grid.metadata["status"] == "unavailable"
    assert grid.metadata["ignition_elevation_m"] is grid.metadata["ignition_burnable"] is None
    assert grid.metadata["elevation_coverage_pct"] == grid.metadata["fuel_coverage_pct"] == 0
