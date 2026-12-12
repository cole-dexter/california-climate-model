"""Offline checks of the weather experiment and provider contracts."""

import gzip
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import h5py
import numpy as np
import pytest
import rasterio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from rasterio.transform import from_origin
from rasterio.warp import transform

from src.api.routes import hazard_evidence as routes
from src.climate import hazard_skill as skill
from src.data_ingestion import hazard_evidence as sources

NOW = datetime(2025, 1, 7, 18, 20, tzinfo=timezone.utc)
HOUR = sources.HOUR


def test_score_archive_walks_forward_and_exposes_rare_event_misses():
    study = skill.forecast_skill()
    assert study["status"] == "available"
    assert study["matched_hours"] == 5914
    assert study["training_cycles"] == 7 and study["test_cycles"] == 15
    assert all(skill._utc(f["cycle"]) - skill._utc(f["last_training_cycle"]) >= 49 * HOUR for f in study["folds"])
    wind, rain = study["indicators"]
    for row in study["indicators"]:
        assert row["n"] == study["matched_hours"]
        for key in ("candidate", "persistence", "raw"):
            metrics = row[key]
            assert (
                metrics["n"]
                == row["n"]
                == sum(metrics[k] for k in ("hits", "misses", "false_alarms", "correct_negatives"))
            )
            assert metrics["hits"] + metrics["misses"] == row["raw"]["hits"] + row["raw"]["misses"]
    assert wind["candidate"]["mae"] < wind["raw"]["mae"] < wind["persistence"]["mae"]
    assert wind["candidate"]["misses"] < wind["raw"]["misses"]
    assert rain["candidate"]["misses"] == 8 > rain["raw"]["misses"]


def test_overlap_and_current_outcomes_cannot_enter_fit(monkeypatch):
    # A cycle 48 hours before testing must still be excluded.
    panel = {}
    for i in (-60, -48, 0, 60):
        stamp = NOW + i * HOUR
        sample = {"wind": 5.0, "rain": 3.0}
        obs = {"wind": 6.0 if i == -60 else 22.0, "rain": 4.0}
        panel[stamp.isoformat()] = {("ABC", stamp + 5 * HOUR): ((sample, obs, sample), False, False)}
    monkeypatch.setattr(skill, "WARMUP", 1)
    first = skill._walk_forward(panel)["folds"][0]
    assert first["cycle"] == NOW.isoformat() and first["training_cycles"] == 1
    assert first["indicators"][0]["candidate"]["bias"] == pytest.approx(-17 + 1 / 41, abs=1e-4)
    panel[(NOW + 60 * HOUR).isoformat()]["ABC", NOW + 65 * HOUR][0][1]["wind"] = 3
    assert first == skill._walk_forward(panel)["folds"][0]


def test_missing_archive_never_returns_spurious_skill(tmp_path, monkeypatch):
    monkeypatch.setattr(skill, "config", SimpleNamespace(data_dir=tmp_path))
    study = skill.forecast_skill()
    assert study["status"] == "unavailable" and not study["indicators"]


def test_gefs_complete_members_and_threshold_equality(monkeypatch):
    hour = NOW.replace(minute=0)
    body = {
        "latitude": 34,
        "longitude": -118,
        "utc_offset_seconds": 0,
        "hourly": {"time": [(hour + i * HOUR).strftime("%Y-%m-%dT%H:%M") for i in range(25)]},
        "hourly_units": {},
    }
    for i in range(31):
        suffix = f"_member{i:02d}" if i else ""
        for key, unit, v in (("precipitation", "mm", 12.7), ("wind_speed_10m", "m/s", 9)):
            body["hourly_units"][key + suffix] = unit
            body["hourly"][key + suffix] = [100, v if i < 15 else 0] + [0] * 23
    body["hourly"]["precipitation_member30"][3] = None
    monkeypatch.setattr(sources, "_read", lambda *a, **kw: json.dumps(body))
    result = sources._ensemble(34, -118, NOW)
    assert result["member_count"] == 30 and result["valid_at"] == (hour + 24 * HOUR).isoformat()
    assert [r["value"] for r in result["readings"][-2:]] == [50, 50]
    body["hourly"]["time"][1] = body["hourly"]["time"][2]
    with pytest.raises(sources._NoSample):
        sources._ensemble(34, -118, NOW)


def test_radar_checks_time_and_smoke_checks_cycle_and_mass_units(monkeypatch):
    monkeypatch.setattr(sources, "_qpe_file", lambda *a: b"file")
    monkeypatch.setattr(sources, "_grib", lambda *a: (12.7, NOW - HOUR, NOW - HOUR))
    assert sources._mrms(34, -118, NOW)["readings"][1]["value"] == "Yes"
    with pytest.raises(sources._NoSample):
        sources._mrms(34, -118, NOW + 6 * HOUR)
    cycle = NOW.replace(minute=0) - 3 * HOUR
    monkeypatch.setattr(sources, "_smoke_file", lambda *a: (b"file", "https://example.org"))
    monkeypatch.setattr(sources, "_grib", lambda *a: (1.2e-8, cycle + 4 * HOUR, cycle))
    assert sources._smoke(34, -118, NOW)["readings"][0]["value"] == 12
    with pytest.raises(ValueError):
        sources._smoke(34, -118, NOW + HOUR)


def test_invalid_grib_and_wrong_field_rejected(monkeypatch):
    with pytest.raises(ValueError):
        sources._grib(b"invalid", 34, -118, "MASSDEN", "[kg/(m^3)]")
    sources._qpe_file.cache_clear()
    monkeypatch.setattr(sources, "_read", lambda *a: gzip.compress(b"GRIBpayload7777"))
    assert sources._qpe_file(100) == b"GRIBpayload7777"
    sources._qpe_file.cache_clear()
    monkeypatch.setattr(sources, "_read", lambda *a: b"1:12:mass:wrong unit\n2:15:temp")
    with pytest.raises(StopIteration):
        sources._smoke_file(NOW)


def test_airnow_filters_units_missing_and_unmeasured_values(monkeypatch):
    text = """AQSID,SiteName,Status,Latitude,Longitude,ValidDate,ValidTime,PM25_Measured,PM25_Unit,PM25
1,Wrong unit,Active,34,-118,01/07/2025,16:00,1,PPB,98
2,Unmeasured,Active,34,-118,01/07/2025,16:00,0,UG/M3,44
3,Measured,Active,34.1,-118,01/07/2025,16:00,1,UG/M3,12
4,Outdated,Active,34,-118,01/07/2025,14:00,1,UG/M3,23"""
    monkeypatch.setattr(sources, "_airnow_file", lambda *a: (text, "url"))
    row = sources._airnow(34, -118, NOW)
    assert row["readings"][0]["value"] == 12
    with pytest.raises(sources._NoSample):
        sources._airnow(37, -118, NOW)


def test_watershed_flow_and_postfire_are_distinct(monkeypatch):
    def point(layer, *args, **kwargs):
        if layer == sources.WBD:
            return [{"huc12": "180701040101", "name": "Basin", "areasqkm": 4.3}]
        return [{"fire_id": "Event", "BCH_Legend": "Moderate", "assessment_date": NOW.timestamp() * 1000}]

    monkeypatch.setattr(sources, "_point", point)
    assert sources._watershed(34, -118, NOW)["readings"][1]["value"] == "180701040101"
    assert sources._postfire(34, -118, NOW)["readings"][1]["value"] == "Moderate"

    def gauge(age, lat):
        return {
            "site": "A",
            "latitude": lat,
            "longitude": -118,
            "observed_at": (NOW - age * HOUR).isoformat(),
            "available_at": NOW.isoformat(),
            "values": {"streamflow_cms": age},
        }

    monkeypatch.setattr(sources, "_stream", lambda *args: [gauge(7, 34), gauge(1, 35), gauge(2, 34.1)])
    assert sources._gauge(34, -118, NOW)["readings"][0]["value"] == 2


def test_smap_selects_nearest_9_km_cell_and_rejects_fill(tmp_path, monkeypatch):
    monkeypatch.setenv("CA_HAZARD_DATA_DIR", str(tmp_path))
    with h5py.File(tmp_path / "SMAP_L4_SM_gph_20250107T163000_Vv8013_001.h5", "w") as h:
        h["cell_lat"] = [[34.1, 34.1], [34, 34]]
        h["cell_lon"] = [[-118, -117.9], [-118, -117.9]]
        for key in ("sm_surface", "sm_rootzone"):
            field = h.create_dataset("Geophysical_Data/" + key, data=[[0.1, 0.2], [0.3, -9999.0]])
            field.attrs["units"] = "m3 m-3"
    result = sources._smap(34.01, -118, NOW)
    assert result["readings"][1]["value"] == 0.3
    assert result["valid_at"] == "2025-01-07T16:30:00+00:00"
    with pytest.raises(sources._NoSample):
        sources._smap(34.01, -118, NOW - HOUR)
    with pytest.raises(sources._NoSample):
        sources._smap(34, -117.9, NOW)
    with pytest.raises(sources._NoSample):
        sources._smap(40, -118, NOW)


def test_mtbs_class_share_excludes_special_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("CA_HAZARD_DATA_DIR", str(tmp_path))
    (tmp_path / "mtbs.json").write_text(
        json.dumps({"product": "MTBS_dNBR6", "postfire_date": "2024-11-12", "event": "Event"})
    )
    x, y = transform("EPSG:4326", "EPSG:32611", [-118], [34])
    with rasterio.open(
        tmp_path / "mtbs_dnbr6.tif",
        "w",
        driver="GTiff",
        height=3,
        width=3,
        count=1,
        dtype="uint8",
        crs="EPSG:32611",
        transform=from_origin(x[0] - 45, y[0] + 45, 30, 30),
        nodata=0,
    ) as r:
        r.write(np.array([[1, 2, 0], [3, 4, 0], [5, 6, 0]], dtype="uint8"), 1)
    result = sources._severity(34, -118, NOW)
    assert [r["value"] for r in result["readings"]] == ["High", 50]
    with pytest.raises(sources._NoSample):
        sources._severity(35, -118, NOW)


def test_route_bounds_and_isolated_failures(monkeypatch):
    def failed(*args):
        raise OSError("/private/operator/file")

    def passed(*args):
        return sources._result(NOW, "OK", sources._value("Precipitation", 0, "mm"))

    monkeypatch.setattr(
        sources, "_PROVIDERS", {"a": ("A", "Forecast", "url", failed), "b": ("B", "Estimate", "url", passed)}
    )
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    assert client.get("/hazard-evidence/sources?latitude=2&longitude=-118").status_code == 422
    assert client.get("/hazard-evidence/forecast-skill").json()["status"] == "available"
    response = client.get("/hazard-evidence/sources?latitude=34&longitude=-118")
    assert response.json()["status"] == "partial"
    assert "/private" not in response.text
    assert response.json()["sources"][0]["readings"] == []
    assert response.json()["sources"][1]["readings"][0]["value"] == 0
    sources._load.cache_clear()
