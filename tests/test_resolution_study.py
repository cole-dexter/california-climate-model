"""Replay sensitivity is a fixed-domain offline experiment, independent of optional services."""

import json
from pathlib import Path

import httpx
import numpy as np
import pytest

from src.climate.models import AtmosphericConditions, GeographicPoint
from src.data_ingestion import landscape
from src.fire_risk import resolution_study as study


def test_matched_runs_use_bundled_data_and_retain_edge_warnings(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("The study must not request live or user-supplied raster data")

    monkeypatch.setattr(httpx, "get", unexpected)
    monkeypatch.setattr(landscape, "_read_file", unexpected)
    monkeypatch.setenv("LANDSCAPE_OFFLINE", "0")
    monkeypatch.setenv("LANDSCAPE_DEM_PATH", str(Path(__file__)))
    study._study.cache_clear()
    report = study.resolution_study()
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert report["status"] == "available" and not report["auto_expand"]
    assert report["domain_width_m"] == 7800 and report["comparison_hour"] == 2
    assert [e["event_id"] for e in report["events"]] == list(study.EVENTS)
    for event in report["events"]:
        assert [(r["terrain"], r["cell_size_m"]) for r in event["runs"]] == [
            ("analytical", 120),
            ("analytical", 40),
            ("mapped", 120),
            ("mapped", 40),
        ]
        for run in event["runs"]:
            assert run["grid_dimension"] * run["cell_size_m"] == report["domain_width_m"]
            assert run["status"] == "available" and run["ignition_burnable"]
            if run["terrain"] == "mapped":
                assert run["elevation_coverage_pct"] == run["fuel_coverage_pct"] == 100
                assert 0 < run["nonburnable_pct"] < 100
            else:
                assert run["elevation_coverage_pct"] is run["fuel_coverage_pct"] is run["nonburnable_pct"] is None
            hourly = run["hourly_acres"]
            assert len(hourly) == event["duration_hours"] and hourly == sorted(hourly)
            assert hourly[-1] == run["burned_area_acres"]
            assert hourly[1] == run["comparison_acres"]
            assert run["boundary_reached"] == (run["first_boundary_hour"] is not None)
            assert not run["boundary_reached"] or run["first_boundary_hour"] > 2
        for pair in event["comparisons"]:
            coarse, fine = [r for r in event["runs"] if r["terrain"] == pair["terrain"]]
            ratio = fine["comparison_cells"] / (9 * coarse["comparison_cells"])
            assert pair["change_pct"] == pytest.approx(100 * (ratio - 1), abs=0.005)
            assert 0 <= pair["overlap_pct"] <= 100
    camp, woolsey, august = report["events"]
    assert [r["first_boundary_hour"] for r in camp["runs"]] == [11, 11, 3, 5]
    assert [r["comparison_acres"] for r in camp["runs"]] == [263.32, 253.04, 526.63, 286.64]
    assert camp["comparisons"][1]["overlap_pct"] == 43.44
    assert woolsey["comparisons"][1]["change_pct"] == -39.88
    assert not any(r["boundary_reached"] for r in august["runs"])
    # The cached result belongs to the service, never to a caller who mutates the response.
    report["events"].clear()
    assert len(study.resolution_study()["events"]) == 3


def test_unverified_raster_is_not_replaced_by_a_fabricated_mapped_run(tmp_path):
    # Exercise the loader on an intact archive with just one invalid per-band digest.
    directory = study.config.data_dir
    manifest = json.loads((directory / study.MANIFEST).read_text())
    key = next(k for k in manifest["array_sha256"] if k.startswith("DEM_2016_195_"))
    manifest["array_sha256"][key] = "0" * 64
    (tmp_path / study.MANIFEST).write_text(json.dumps(manifest))
    fine = study.ARCHIVES[40]
    (tmp_path / fine).write_bytes((directory / fine).read_bytes())
    data = study._read_tiles(tmp_path)
    assert key not in data and len(data) == 5
    bounds = tuple(float(s) for s in key.split("_")[-1].split(","))
    row, frames = study._run({}, 40, study._tile(data, bounds, 195))
    assert row["status"] == "unavailable" and not row["hourly_acres"]
    assert row["comparison_acres"] is row["burned_area_acres"] is None and frames == []
    assert row["elevation_coverage_pct"] == 0 and row["fuel_coverage_pct"] == 100
    assert study._contrast("mapped", bounds, [None, {}])["change_pct"] is None
    (tmp_path / fine).write_bytes(b"damaged")
    assert study._read_tiles(tmp_path) == {}


def test_nonburnable_is_observed_zero_and_nodata_is_unavailable():
    n = 65
    bounds = landscape._bounds(39.81, -121.43, 120, n)
    suffix = f"2016_{n}_{landscape._bbox(bounds)}"
    fuels = np.full((n, n), 104, dtype=np.int16)
    fuels[32, 32] = 98
    data = {"DEM_" + suffix: np.full((n, n), 100), "FBFM40_" + suffix: fuels}
    tile = study._tile(data, bounds, n)
    options = {
        "ignition_point": GeographicPoint(39.81, -121.43),
        "conditions": AtmosphericConditions(28, 12, 1013.25, 14, 45, 0, 10, 18, 7),
        "time_hours": 2,
    }
    result, frames = study._run(options, 120, tile)
    assert result["status"] == "nonburnable" and result["ignition_burnable"] is False
    assert result["comparison_acres"] == result["burned_area_acres"] == 0
    assert result["hourly_acres"] == [0, 0] and study._comparison_geometry(frames) is None
    fuels[0, 0] = -9999
    missing, _ = study._run(options, 120, study._tile(data, bounds, n))
    assert missing["status"] == "unavailable" and missing["burned_area_acres"] is None


def test_study_suppresses_comparisons_when_grid_is_clipped(monkeypatch):
    # A 2 h snapshot that already touches the edge is not suitable for a paired effect.
    monkeypatch.setattr(study, "WIDTH_M", 120 * 9)
    row, frames = study._run(
        {
            "ignition_point": GeographicPoint(34.235, -118.701),
            "conditions": AtmosphericConditions(33, 10, 1013.25, 18, 45, 0, 10, 18, 7),
            "time_hours": 2,
        },
        120,
        None,
    )
    assert row["boundary_reached"] and row["first_boundary_hour"] <= 2
    assert row["comparison_acres"] > 0 and study._comparison_geometry(frames) is None


def test_replay_export_retains_matching_hours_and_clip_flags():
    replay = study.resolution_replay("camp_fire_2018")
    assert replay["status"] == "available" and replay["type"] == "FeatureCollection"
    frames = replay["features"]
    assert len(frames) == 11
    assert [f["properties"]["boundary_reached"] for f in frames] == [False] * 4 + [True] * 7
    assert frames[1]["properties"]["burned_acres"] == 286.64
    assert frames[1]["properties"]["timestamp"] == "2018-11-08T08:00:00-08:00"
    assert frames[1]["properties"]["modeled"] and frames[1]["geometry"]["type"] in ("Polygon", "MultiPolygon")
    with pytest.raises(ValueError):
        study.resolution_replay("camp_fire_2018", "mapped", 70)
