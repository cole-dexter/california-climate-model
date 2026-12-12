"""Numerical and provenance checks for the six archived GeoMAC comparisons."""

import json
from pathlib import Path

import numpy as np
import pytest
from rasterio.features import rasterize
from rasterio.transform import from_bounds

from src.data_ingestion.historical_weather import HOUR, _utc
from src.data_ingestion.landscape import _bounds
from src.fire_risk import perimeter_validation as study


@pytest.fixture(scope="module")
def report():
    return study.perimeter_report()


def test_perimeter_updates_use_local_creation_time(report):
    assert report["grid_dimension"] == 121
    assert report["ensemble_members"] == 32
    camp, woolsey = report["events"]
    assert camp["observations"][0]["observed_at"] == "2018-11-08T17:54:00-08:00"
    assert camp["observations"][0]["elapsed_hours"] == 11.35
    assert camp["infrared_object_ids"] == [1052, 5761]
    assert woolsey["infrared_object_ids"] == [5760]
    assert "possible_date_only" in camp["observations"][1]["quality_flags"]
    assert "ignition_cell_outside_map" in woolsey["observations"][0]["quality_flags"]
    assert not woolsey["infrared_arrival"]
    for event in (camp, woolsey):
        assert event["scored_cells"] + event["missing_fuel_cells"] == 121**2
        assert len(event["observations"]) == 3
        for item in event["observations"]:
            assert item["elapsed_hours"] == round((_utc(item["observed_at"]) - _utc(event["start"])) / HOUR, 4)
            assert f"objectIds={item['object_id']}" in item["source_url"]
            assert [r["model"] for r in item["runs"]] == ["baseline", "grid", "terrain", "ensemble"]
            assert item["runs"][0]["predicted_acres"] == item["runs"][1]["predicted_acres"]
            assert not item["boundary_reached"]
            assert all(0 <= r["brier_score"] <= 1 for r in item["runs"])
        for row in event["arrival"]:
            assert row["interval_cells"] > 0
            assert row["on_time_pct"] + row["early_pct"] + row["missed_pct"] == pytest.approx(100, abs=0.00002)
    json.dumps(report, allow_nan=False)


def test_overlay_is_registered_to_scored_cells(report):
    for event in report["events"]:
        features = study.perimeter_geojson(event["event_id"])["features"]
        transform = from_bounds(*_bounds(event["latitude"], event["longitude"], 600, 121), 121, 121)
        for update in event["observations"]:
            masks = {
                f["properties"]["model"]: rasterize([f["geometry"]], out_shape=(121, 121), transform=transform).astype(
                    bool
                )
                for f in features
                if f["properties"]["object_id"] == update["object_id"]
            }
            assert int(masks["observed"].sum()) == update["observed_cells"]
            np.testing.assert_array_equal(masks["mapping_band"], study._map_band(masks["observed"]))
            for row in update["runs"]:
                assert int((masks[row["model"]] & masks["observed"]).sum()) == row["intersection_cells"]
                assert int((masks[row["model"]] | masks["observed"]).sum()) == row["union_cells"]
        json.dumps(features, allow_nan=False)
    with pytest.raises(ValueError):
        study.perimeter_geojson("unknown")


def test_photo_evidence_is_aggregate_and_time_bounded(report):
    camp, woolsey = report["events"]
    assert woolsey["nist"] is None
    nist = camp["nist"]
    points = [
        f["properties"]
        for f in study.perimeter_geojson(camp["event_id"])["features"]
        if f["properties"]["model"] == "nist"
    ]
    assert nist["source_rows"] == 30
    assert nist["cells"] == len(points) == 19
    assert all(p["sheet"] and p["row"] > 1 and p["observed_at"].startswith("2018-11-") for p in points)
    for row in nist["runs"]:
        if row["model"] == "ensemble":
            assert row["by_report_cells"] == sum(p["ensemble_probability"] >= 0.5 for p in points)
            continue
        times = (p["arrival_hours"][row["model"]] for p in points)
        assert row["by_report_cells"] == sum(t is not None and t <= p["elapsed_hours"] for t, p in zip(times, points))


def test_probability_score_uses_every_member_and_excludes_missing_fuel():
    pred = np.array([[0.75, 0.5], [0.25, 1.0]])
    obs = np.array([[True, False], [True, False]])
    valid = np.array([[True, True], [True, False]])
    s = study._score("ensemble", pred, obs, valid)
    assert s["intersection_cells"] == 1 and s["union_cells"] == 3
    assert s["iou"] == 0.33333
    assert s["precision"] == s["recall"] == 0.5
    assert s["brier_score"] == pytest.approx((0.25**2 + 0.5**2 + 0.75**2) / 3)
    assert s["interior_brier_score"] is None


def test_intervals_exclude_changes_at_edges_and_withdrawals():
    first = np.zeros((15, 15), dtype=bool)
    first[2:5, 2:5] = True
    second = np.ones_like(first)
    last = second.copy()
    last[12, 12] = False
    eligible, none = study._intervals([first, second, last], np.ones_like(first))
    assert eligible[9, 8] and not eligible[0, 5]
    assert not eligible[4, 5] and not eligible[11, 12]
    assert not none.any()
    row = study._arrival("grid", [first, second, last], [eligible, none])
    assert row["on_time_pct"] == 100


def test_weather_never_uses_future_reading():
    data = json.loads((Path(study.config.data_dir) / "progression" / "manifest.json").read_text())
    event = data["events"]["camp_fire_2018"]
    start = _utc(event["start"])
    event["weather"][0]["observed"] = (start + HOUR).isoformat()
    with pytest.raises(ValueError, match="after interval start"):
        study._weather(event, start, len(event["weather"]))


def test_corrupt_observations_do_not_trigger_model_fallback(tmp_path):
    source = Path(study.config.data_dir) / "progression"
    for name in ("manifest.json", "landscape.npz"):
        (tmp_path / name).write_bytes((source / name).read_bytes())
    (tmp_path / "camp_fire_2018.geojson").write_text("{}")
    with pytest.raises(ValueError, match="digest mismatch"):
        study._study(tmp_path, ())
