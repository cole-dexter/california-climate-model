"""Environmental feeds are tested offline against real extracts and unit-level fixtures."""

import io
import json
from datetime import datetime, timedelta

import h5py
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.environment import router
from src.data_ingestion import environment as env

app = FastAPI()
app.include_router(router, prefix="/api/v1")
client = TestClient(app)
point = {"latitude": 34.1408, "longitude": -118.8062}
cutoff = env._instant("2025-01-07T22:05:00Z")


def test_archival_query_is_local_and_has_no_automatic_hazard_inputs(monkeypatch):
    monkeypatch.setattr(env, "fetch", lambda *args: pytest.fail("No feed calls in archive mode"))
    response = client.get("/api/v1/environment/nearby", params=point)
    assert response.status_code == 200
    record = response.json()
    assert record["mode"] == "archive" and not record["environment"]
    assert {r["id"] for r in record["sources"]} == set(env.SOURCES)
    assert all(row["distance_km"] <= 50 for row in record["observations"])
    assert any(o["site"] == "WOOLSEY" for o in record["observations"])
    assert sum(s["count"] for s in record["sources"]) == len(record["observations"])


def test_historic_granules_respect_publication_time():
    output = env.nearby(**point, as_of=cutoff)
    abi = [r for r in output["observations"] if r["source"] == "goes"]
    assert abi and abi[0]["values"]["frp_mw"] > 0
    assert all(env._instant(r["observed_at"]) <= cutoff for r in output["observations"])
    assert not any(
        r["source"] == "goes" for r in env.nearby(**point, as_of=env._instant("2025-01-07T22:04:00Z"))["observations"]
    )
    assert "streamflow_cms" not in output["environment"]


@pytest.mark.parametrize(
    "bad",
    [
        {"latitude": 0},
        {"longitude": 122},
        {"radius_km": -1},
        {"radius_km": 1000},
        {"as_of": "2024-01-01T12:00:00"},
        {"as_of": "2099-01-01T00:00:00Z"},
        {"as_of": "2020-01-01T12:00:00Z", "live": True},
    ],
)
def test_invalid_coordinates_or_time(bad):
    assert client.get("/api/v1/environment/nearby", params={**point, **bad}).status_code == 422


def test_live_partial_outage_never_fills_from_archived_readings(monkeypatch):
    now = datetime.now(env.UTC)

    def mocked(key, *args):
        if key == "raws":
            raise OSError("disconnected")
        if key == "usgs":
            return [
                env._row("usgs", "ok", 34.14, -118.8, now - timedelta(minutes=1), streamflow_cms=3.2),
                env._row("usgs", "stale", 34.14, -118.8, now - timedelta(hours=7), streamflow_cms=4),
                env._row("usgs", "future", 34.14, -118.8, now + timedelta(minutes=1), streamflow_cms=5),
                env._row("usgs", "far", 40, -118.8, now, streamflow_cms=7),
                env._row("usgs", "bad", 34.14, -118.8, now, streamflow_cms=float("nan")),
            ]
        return []

    monkeypatch.setattr(env, "fetch", mocked)
    result = env.nearby(**point, live=True)
    assert result["environment"]["streamflow_cms"] == 3.2
    assert [r["site"] for r in result["observations"] if r["source"] == "usgs"] == ["ok"]
    states = {s["id"]: s["status"] for s in result["sources"]}
    assert states["raws"] == "unavailable" and states["goes"] == "empty"
    assert states["usgs"] == "available"


def test_treatment_is_an_intersection_and_not_a_nearby_fuel_break():
    archive = env._snapshot(env.config.data_dir / "environment/snapshot.json")
    hit = archive["treatment"][0]
    stamp = env._instant(hit["available_at"]) + timedelta(days=1)
    assert env._select("treatment", [hit], hit["latitude"], hit["longitude"], 50, stamp, False)
    assert not env._select("treatment", [hit], hit["latitude"] + 0.01, hit["longitude"], 50, stamp, False)


def test_agency_units_and_field_quality(monkeypatch):
    station = {
        "geometry": {"x": -118, "y": 34},
        "attributes": {
            "MesoWestStationID": "A",
            "ObservedDate": 1700000000000,
            "WindSpeedMPH": "10 mph",
            "WindSpeedPeak": "17 mph",
            "WindDirDegrees": "90 degrees ",
            "AirTempStandPlace": "50 deg. F",
            "RelativeHumidity": "107 % ",
        },
    }
    monkeypatch.setattr(env, "_read", lambda *a, **kw: json.dumps({"features": [station]}))
    record = env._arc("raws", 34, -118, 10, cutoff)[0]
    assert record["values"] == dict(temperature_c=10, wind_speed_ms=4.47, wind_direction_deg=90, wind_gust_ms=7.6)
    station["geometry"] = {"coordinates": [-118, 34]}
    station["properties"] = {
        "monitoring_location_id": "USGS-0",
        "parameter_code": "00060",
        "unit_of_measure": "ft^3/s",
        "time": cutoff.isoformat(),
        "last_modified": cutoff.isoformat(),
        "value": "100",
    }
    assert env._stream(34, -118, 10)[0]["values"]["streamflow_cms"] == 2.8317
    monkeypatch.setattr(
        env,
        "_read",
        lambda *a, **kw: (
            b"STATION_ID,SENSOR_NUMBER,OBS DATE,VALUE,UNITS\nDAN,3,20250106 0500,10,INCHES\nDAN,3,20250107 0500,m,INCHES\n"
        ),
    )
    assert env._snow(37.9, -119.25, 10, cutoff)[0]["values"]["snow_water_equivalent_mm"] == 254


def test_firms_rejects_low_confidence_and_other_heat():
    content = b"latitude,longitude,confidence,satellite,acq_date,acq_time,frp,type\n"
    for conf, kind in (("nominal", 0), ("low", 0), ("h", 2)):
        content += f"35,-119,{conf},N20,2025-01-07,549,5,{kind}\n".encode()
    rows = env.firms(content)
    assert len(rows) == 1 and rows[0]["observed_at"] == "2025-01-07T05:49:00+00:00"


def test_glm_reinterprets_unsigned_packed_energy_and_filters_quality_flags():
    buf = io.BytesIO()
    with h5py.File(buf, "w") as f:
        f.attrs["time_coverage_end"] = np.bytes_("2025-01-07T22:00:00Z")
        f["flash_lat"] = [34, 34, 52, 35]
        f["flash_lon"] = [-118] * 4
        f["flash_quality_flag"] = [0, 1, 0, 0]
        f["flash_energy"] = np.array([-20, 2, 3, -1], dtype="int16")
        f["flash_energy"].attrs.update({"_Unsigned": np.bytes_("true"), "scale_factor": 1e-15, "_FillValue": -1})
    rows = env.satellite("glm", buf.getvalue())
    assert len(rows) == 1 and rows[0]["values"]["flash_energy_j"] == pytest.approx(65516e-15, abs=1e-23)


def test_abi_grid_projection_matches_palisades_scene():
    # First retained pixel in NOAA ABI CONUS scan 2025-01-07T22:03:54.5Z.
    buf = io.BytesIO()
    with h5py.File(buf, "w") as f:
        f.attrs["time_coverage_end"] = np.bytes_("2025-01-07T22:03:54.5Z")
        f["x"] = np.arange(2500)
        f["x"].attrs.update({"scale_factor": 5.6e-5, "add_offset": -0.069972})
        f["y"] = np.arange(1500)
        f["y"].attrs.update({"scale_factor": -5.6e-5, "add_offset": 0.128212})
        proj = f.create_group("goes_imager_projection")
        proj.attrs.update(
            {
                "perspective_point_height": 35786023,
                "longitude_of_projection_origin": -137,
                "semi_major_axis": 6378137,
                "semi_minor_axis": 6356752.31414,
            }
        )
        mask = f.create_dataset("Mask", (1500, 2500), "i2", chunks=(50, 50), fillvalue=100)
        mask[586, 2050] = 30
        mask[586, 2051] = 35
        power = f.create_dataset("Power", (1500, 2500), "f4", chunks=(50, 50), fillvalue=-9.0)
        power[586, 2050] = 504.927
    rows = env.satellite("goes", buf.getvalue())
    assert len(rows) == 1
    assert rows[0]["latitude"] == pytest.approx(34.088676, abs=0.00001)
    assert rows[0]["longitude"] == pytest.approx(-118.543558, abs=0.00001)
    assert rows[0]["values"] == {"fire_mask": 30, "frp_mw": 504.927}


def test_latest_granule_is_available_and_within_time_window(monkeypatch):
    keys = [
        "OR_ABI-L2-FDCC-M6_G18_s20250072201172_e20250072203545_c" + t + ".nc"
        for t in ("20250072204146", "20250072206146")
    ]

    def objects(url, **params):
        return (
            "<ListBucketResult>"
            + "".join("<Key>" + params["prefix"] + k + "</Key>" for k in keys)
            + "</ListBucketResult>"
        ).encode()

    monkeypatch.setattr(env, "_read", objects)
    assert env._satellite_key("goes", cutoff).endswith(keys[0])


def test_fems_site_and_observed_fuel_are_preserved(monkeypatch):
    sample = {
        "geometry": {"x": -118.304, "y": 34.585},
        "attributes": {
            "Site_Name": "SCE-Lincoln Crest",
            "Fuel_Type": "Chamise",
            "Sample": 1718712000000,
            "Sample_Average_Value": 116.9,
            "Modified_time": 1719447277236,
        },
    }
    monkeypatch.setattr(env, "_read", lambda *a, **kw: json.dumps({"features": [sample]}))
    rows = env._arc("nfmd", 34.585, -118.304, 10, cutoff)
    assert rows[0]["values"] == {"fuel_moisture_pct": 116.9}
    assert "Chamise" in rows[0]["site"]
    assert not env._select("nfmd", rows, 34.585, -118.304, 10, cutoff, True)
    assert not env._select("nfmd", rows, 34.585, -118.304, 10, env._instant("2024-06-20T00:00:00Z"), False)
