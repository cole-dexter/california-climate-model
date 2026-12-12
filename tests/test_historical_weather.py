"""Offline provenance, temporal consistency and exclusion tests for weather archives."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.data_ingestion import historical_weather as history

DATA = Path(__file__).resolve().parents[1] / "data"
BENCHMARKS = {b["id"]: b for b in json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]}
CASE = BENCHMARKS["palisades_fire_2025"]


def test_full_case_coverage_and_station_quality():
    observed, timed, forecast = set(), set(), set()
    for key, bm in BENCHMARKS.items():
        weather, info = history.benchmark_weather(bm)
        if key.endswith("_control"):
            assert not weather and info["status"] == "unavailable"
            continue
        assert len(weather) == bm["run_hours"], (key, info)
        observed.add(key)
        if info["timing"] == "documented":
            timed.add(key)
            assert info["timing_url"].startswith("https://www.fire.ca.gov/")
        else:
            assert info["reason"]
        assert info["station"] and info["distance_km"] <= 80
        for raw, aligned in zip(info["observation_times"], info["valid_times"]):
            assert abs(datetime.fromisoformat(raw) - datetime.fromisoformat(aligned)) <= timedelta(minutes=20)
        predicted, source = history.benchmark_weather(bm, "forecast")
        if predicted:
            forecast.add(key)
            assert info["valid_times"] == source["valid_times"]
            assert len(predicted) == len(weather)
            assert source["distance_km"] <= 2.15
            start = datetime.fromisoformat(info["start_time"])
            cycle = datetime.fromisoformat(source["cycle_time"])
            for stamp in source["published"].values():
                assert cycle <= datetime.fromisoformat(stamp) <= start
    assert len(observed) == 30
    assert len(timed) == 11
    assert len(forecast) == 6 and forecast <= timed


def test_palisades_station_units_and_forecast_reference():
    observed, meta = history.benchmark_weather(CASE, hours=6)
    assert len(observed) == 6
    assert meta["station"] == "SMO"
    assert meta["valid_times"][0] == "2025-01-07T11:00:00-08:00"
    assert meta["observation_times"][0] == "2025-01-07T18:51:00+00:00"
    assert observed[0].temperature == pytest.approx((65 - 32) * 5 / 9, abs=0.001)
    assert observed[0].wind_speed == pytest.approx(14 * 1852 / 3600, abs=0.001)
    forecast, info = history.benchmark_weather(CASE, "forecast", hours=6)
    assert info["cycle_time"] == "2025-01-07T12:00:00+00:00"
    assert forecast[0].temperature == pytest.approx(17.49, abs=0.01)
    assert forecast[0].wind_direction == pytest.approx(15.9, abs=0.1)
    assert forecast[0].wind_speed == pytest.approx(9.81, abs=0.01)


def test_nonmatching_dates_cannot_enter_as_of_forecast():
    for key in ("line_fire_2024", "bridge_fire_2024"):
        weather, meta = history.benchmark_weather(BENCHMARKS[key])
        assert weather and meta["timing"] == "date_only"
        assert "predates benchmark" in meta["reason"]
        assert not history.benchmark_weather(BENCHMARKS[key], "forecast")[0]


@pytest.mark.parametrize("failure", ["late", "missing_issue", "bad_timing", "missing_hour", "nan", "stale", "absent"])
def test_reject_incomplete_unverified_or_misaligned_archive(failure, tmp_path, monkeypatch):
    mode = "observed" if failure == "stale" else "forecast"
    name = f"{mode}.json"
    archive = json.loads((DATA / "historical_weather" / name).read_text())
    case = archive["cases"][CASE["id"]]
    if failure == "late":
        case["metadata"]["published"]["7"] = "2025-01-08T01:00:00+00:00"
        case["metadata"]["issue_time"] = "2025-01-08T01:00:00+00:00"
    elif failure == "missing_issue":
        del case["metadata"]["published"]["7"]
    elif failure == "bad_timing":
        case["metadata"]["timing"] = "date_only"
    elif failure == "missing_hour":
        del case["rows"][2]
    elif failure == "nan":
        case["rows"][0]["humidity"] = float("nan")
    elif failure == "stale":
        case["rows"][0]["observed"] = "2025-01-07T10:00:00+00:00"
    if failure != "absent":
        (tmp_path / "historical_weather").mkdir()
        (tmp_path / "historical_weather" / name).write_text(json.dumps(archive))
    monkeypatch.setattr(history.config, "data_dir", tmp_path)
    result, info = history.benchmark_weather(CASE, mode)
    assert not result and info["status"] == "unavailable" and info["reason"]


def test_missing_station_wind_came_from_precise_minute_not_interpolation():
    archive = json.loads((DATA / "historical_weather" / "observed.json").read_text())
    case = archive["cases"]["mckinney_fire_2022"]
    assert case["metadata"]["station"] == "SIY"
    assert "asos1min.py" in case["metadata"]["wind_url"]
    wind = next(row for row in case["rows"] if "wind_from_exact_minute" in row["flags"])
    assert wind["valid"] == "2022-07-30T04:00:00+00:00"
    assert wind["wind_direction"] == 284
    assert wind["wind_speed"] == pytest.approx(7 * 1852 / 3600, abs=0.001)


def test_hrrr_projection_matches_palisades_grib_grid_cell():
    from scripts.archive_weather import grid_xy

    x, y, angle = grid_xy(34.072, -118.542)
    # NOAA HRRR Jan 7 2025 12Z f07 UGRD, GRIB2 section 3. Origin is southwest.
    assert round((x + 2697520.1425) / 3000) == 257
    assert round((y + 1587306.1526) / 3000) == 439
    assert angle < 0
