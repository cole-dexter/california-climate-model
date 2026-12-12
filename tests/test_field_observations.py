"""Offline coverage of the field-observation feeds, including time, metadata, units and outages."""

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.field_observations import router
from src.data_ingestion import field_observations as field
from src.data_ingestion import environment as env

app = FastAPI()
app.include_router(router, prefix="/api/v1")
client = TestClient(app)
endpoint = "/api/v1/field-observations"
malibu = {"latitude": 34.1408, "longitude": -118.8062}
tahoe = {"latitude": 39.2, "longitude": -120.2}


def test_packaged_sample_is_local_and_aged_at_capture(monkeypatch):
    monkeypatch.setattr(field, "_read", lambda *a, **k: pytest.fail("No requests in archive mode"))
    response = client.get(endpoint, params=malibu)
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "archive"
    assert {row["id"] for row in data["sources"]} == set(field.SOURCES)
    assert all(row["url"].startswith("https://") and row["retrieved_at"] for row in data["sources"])
    assert len(data["observations"]) == sum(row["count"] for row in data["sources"])
    assert any(p["source"] == "raws" for p in data["observations"])
    cutoff = field._instant(data["as_of"])
    for p in data["observations"]:
        assert 0 <= p["distance_km"] <= 75
        assert p["age_minutes"] == round((cutoff - field._instant(p["observed_at"])).total_seconds() / 60, 1)
        assert p["age_minutes"] <= field.SOURCES[p["source"]][2] * 60
    higher = field.field_observations(**tahoe)
    assert any(p["source"] == "snotel" and p["elevation_m"] > 1800 for p in higher["observations"])
    assert len({p["site"] for p in higher["observations"] if p["kind"] == "station"}) == sum(
        p["kind"] == "station" for p in higher["observations"]
    )


@pytest.mark.parametrize("params", [{"latitude": -1}, {"longitude": 116}, {"radius_km": 0}, {"radius_km": 1000}])
def test_outside_search_bounds(params):
    assert client.get(endpoint, params={**malibu, **params}).status_code == 422


def test_raws_keeps_zero_wind_and_validates_independent_units():
    data = {
        "properties": {
            "stationId": "EXCC1",
            "timestamp": "2026-12-12T09:38:00+00:00",
            "windSpeed": {"value": 0, "unitCode": "wmoUnit:km_h-1", "qualityControl": "V"},
            "windGust": {"value": 36, "unitCode": "wmoUnit:km_h-1", "qualityControl": "S"},
            "relativeHumidity": {"value": 110, "unitCode": "wmoUnit:percent", "qualityControl": "V"},
            "temperature": {"value": 10, "unitCode": "wmoUnit:degC", "qualityControl": "V"},
            "elevation": {"value": 1524, "unitCode": "wmoUnit:m"},
        }
    }
    site = dict(name="Example", lat=34, lon=-118)
    (row,) = field._raws([env._raws_record(data, "EXCC1", site)])
    assert row["site"] == "EXCC1" and row["elevation_m"] == 1524
    assert row["wind_ms"] == 0 and row["gust_ms"] == 10
    assert row["temperature_c"] == 10 and row["humidity_pct"] is None
    data["properties"]["temperature"]["qualityControl"] = "X"
    data["properties"]["windGust"]["unitCode"] = "mph"
    record = env._raws_record(data, "EXCC1", site)
    assert "temperature_c" not in record["values"] and "wind_gust_ms" not in record["values"]
    with pytest.raises(ValueError):
        env._raws_record(data, "WRONG", site)


def test_snotel_uses_station_standard_time_in_summer_and_skips_missing():
    sites = [
        dict(
            stationTriplet="111:CA:SNTL",
            networkCode="SNTL",
            stateCode="CA",
            name="Mountain",
            elevation=7000,
            dataTimeZone=-8,
            latitude=39.2,
            longitude=-120.2,
        )
    ]
    series = [
        dict(
            stationTriplet="111:CA:SNTL",
            data=[
                dict(
                    stationElement=dict(elementCode="TOBS", durationName="HOURLY", storedUnitCode="degF"),
                    values=[dict(date="2026-07-17 13:00", value=68), dict(date="2026-07-17 14:00", value=None)],
                )
            ],
        )
    ]
    (row,) = field._snotel(sites, series)
    assert row["temperature_c"] == 20 and row["observed_at"] == "2026-07-17T21:00:00+00:00"
    series[0]["data"][0]["stationElement"]["storedUnitCode"] = "degC"
    with pytest.raises(ValueError):
        field._snotel(sites, series)


def test_firms_points_confidence_platform_time_and_duplicates():
    header = b"latitude,longitude,acq_date,acq_time,satellite,confidence,frp,scan,track,type\n"
    raw = header
    for code, confidence, power, kind in [
        ("N21", "nominal", 2, 0),
        ("N21", "nominal", 2, 0),
        ("N20", "high", 3, 0),
        ("N21", "low", 4, 0),
        ("N21", "high", 5, 2),
        ("N21", "high", "NaN", 0),
    ]:
        raw += f"35,-119,2026-07-17,35,{code},{confidence},{power},0.41,0.38,{kind}\n".encode()
    (row,) = field._firms("N21", raw)
    assert row["observed_at"] == "2026-07-17T00:35:00+00:00"
    assert row["scan_km"] == 0.41 and row["frp_mw"] == 2 and row["kind"] == "detection"
    assert field._firms("N20", raw)[0]["frp_mw"] == 3
    assert field._firms("N", header) == []
    with pytest.raises(ValueError):
        field._firms("N20", b"<html>not data</html>")


def test_timestamps_before_deduplication_and_radius_filtering():
    now = datetime.now(field.UTC)
    rows = [
        dict(site="a", lat=34, lon=-118, observed_at=(now - timedelta(minutes=m)).isoformat())
        for m in [-1, 11, 20, 181]
    ]
    rows.append({**rows[1], "site": "b", "lat": 36})
    found, stale = field._select({"rows": rows}, "raws", 34, -118, 50, now)
    assert stale == 1 and len(found) == 1 and found[0]["age_minutes"] == 11


def test_live_outage_is_distinct_from_empty_and_never_uses_archive(monkeypatch):
    now = datetime.now(field.UTC)

    def fake(key, bucket, *args):
        if key == "snotel":
            raise ValueError("bad source")
        rows = []
        if key in {"raws", "N20"}:
            hours = 1 if key == "raws" else 25
            rows = [dict(lat=34.14, lon=-118.8, observed_at=(now - timedelta(hours=hours)).isoformat())]
        return {"rows": rows, "retrieved_at": now.isoformat()}

    monkeypatch.setattr(field, "_fetch", fake)
    result = field.field_observations(**malibu, live=True)
    states = {s["id"]: s["status"] for s in result["sources"]}
    assert states == {"raws": "available", "snotel": "unavailable", "N20": "stale", "N21": "empty", "N": "empty"}
    assert [p["source"] for p in result["observations"]] == ["raws"]


def test_missing_archive_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(field.config, "data_dir", tmp_path)
    report = field.field_observations(**malibu)
    assert not report["observations"] and report["as_of"] is None
    assert all(s["status"] == "unavailable" for s in report["sources"])
