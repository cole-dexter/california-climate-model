"""Tests for the bundled observation history, independent of network access."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import history

app = FastAPI()
app.include_router(history.router, prefix="/api/v1/history")
client = TestClient(app)
url = "/api/v1/history/counties"


def test_counties_and_anomalies():
    data = client.get(url).json()
    assert data["baseline"] == [1991, 2020]
    assert {county["fips"] for county in data["counties"]} == {f"06{n:03d}" for n in range(1, 116, 2)}
    by_fips = {county["fips"]: county for county in data["counties"]}
    for county in data["counties"]:
        reference = by_fips[county["reference"]]
        assert reference["climate_division"] == county["climate_division"]
        assert [r["high_vpd_days"] for r in county["annual"]] == [r["high_vpd_days"] for r in reference["annual"]]
        assert county["rings"] and len(county["era5_cell"]) == 2
        annual = county["annual"]
        assert [row["year"] for row in annual] == list(range(1991, data["last_year"] + 1))
        for metric in history.METRICS:
            assert abs(sum(row["anomaly"][metric] for row in annual[:30]) / 30) < 0.001
        assert all(0 <= row["high_vpd_days"] <= 366 and row["precipitation_mm"] >= 0 for row in annual)


def test_alameda_noaa_cross_check_and_query_errors():
    data = client.get(url, params={"fips": "06001"}).json()
    [county] = data["counties"]
    assert county["name"] == "Alameda"
    # NOAA Climate at a Glance, Alameda County, Jan–Dec 2025, in °F and inches.
    row = next(row for row in county["annual"] if row["year"] == 2025)
    assert row["temperature_c"] * 1.8 + 32 == pytest.approx(60.2, abs=0.06)
    assert row["precipitation_mm"] / 25.4 == pytest.approx(15.58, abs=0.005)
    assert client.get(url, params={"fips": "06000"}).status_code == 404
    assert client.get(url, params={"fips": "xx"}).status_code == 422


def test_linear_trend_and_incomplete_data(monkeypatch, tmp_path: Path):
    series = [[year, 55, year * 2] for year in range(35)]
    data = history._summarize({"annual": series}, 1991, 2025)
    assert data["normal"]["temperature_c"] == 14.5
    assert data["trend_per_decade"] == {"temperature_c": 10, "precipitation_mm": 0, "high_vpd_days": 20}
    with pytest.raises(ValueError):
        history._summarize({"annual": series[:-1]}, 1991, 2025)
    monkeypatch.setattr(history.config, "data_dir", tmp_path)
    assert client.get(url).status_code == 503
