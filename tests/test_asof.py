"""Publication, projection, Bayesian and optional performance tests."""

import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pytest

from scripts import benchmark_front
from src.climate.hazards import HazardHour
from src.data_ingestion import wind_archive as hrrr
from src.data_ingestion.front_inputs import weather_fields
from src.fire_risk.observation_value import eligible_observation, ensemble_readings, reading_value

UTC = timezone.utc
CYCLE = datetime(2024, 8, 6, 0, tzinfo=UTC)
VALID = CYCLE + timedelta(hours=12)
START = CYCLE + timedelta(hours=6)
INDEX = """1:12:d=2024080600:UGRD:10 m above ground:12 hour fcst:
2:16:d=2024080600:VGRD:10 m above ground:12 hour fcst:
3:23:d=2024080600:REFC:surface:12 hour fcst:"""


def test_weighted_brier_identity_and_impossible_reading():
    w = np.array([1.0, 2.0, 5.0])
    likelihood = np.array([[0.1, 0.9, 0], [0.3, 0.7, 0], [0.8, 0.2, 0]])
    event = np.array([0, 1, 1])
    p, q = ensemble_readings(event, likelihood, w)
    assert p[2] == 0 and q[2] == pytest.approx(0.875)
    result = reading_value(p, q)
    assert result.prior == pytest.approx(0.875)
    prior = np.average((event - 0.875) ** 2, weights=w)
    posterior = np.average((((event[:, None] - q) ** 2) * likelihood).sum(1), weights=w)
    assert result.gain == pytest.approx(prior - posterior)
    assert reading_value([0.1, 0.9], [0.25, 0.25]).gain == 0
    values = reading_value([[0.5, 0.5], [0.2, 0.8]], [[0, 1], [1, 0]])
    np.testing.assert_allclose(values.gain, [0.25, 0.16])


def test_invalid_distributions():
    for p, q in [([0, 0], [1, 0]), ([1], [np.nan]), ([1.001, -0.001], [1, 0]), ([], []), ([1], [0, 1]), (1, 1)]:
        with pytest.raises(ValueError):
            reading_value(p, q)
    for w in ([0, 0], [1, -1], [1], [np.nan, 0]):
        with pytest.raises(ValueError):
            ensemble_readings([1, 0], [[1], [1]], w)
    with pytest.raises(ValueError):
        ensemble_readings([1, 2], [[1], [1]])
    with pytest.raises(ValueError):
        ensemble_readings([0, 1], [[1], [0]])


def test_half_open_exact_clocks_across_fall_back():
    zone = ZoneInfo("America/Los_Angeles")
    first = datetime(2024, 11, 3, 1, 45, tzinfo=zone, fold=0)
    later = datetime(2024, 11, 3, 1, 15, tzinfo=zone, fold=1)
    assert eligible_observation(acquired=first, published=later, cutoff=later)
    assert not eligible_observation(acquired=first, published=first, cutoff=later, expires=later)
    assert not eligible_observation(acquired=later, published=first, cutoff=VALID + timedelta(days=120))
    with pytest.raises(ValueError):
        eligible_observation(acquired=first, published=later, cutoff=later.replace(tzinfo=None))


def test_range_and_paired_fields_only():
    assert hrrr.wind_range(INDEX, CYCLE, 12) == (12, 22)
    for bad in [
        INDEX + chr(10) + INDEX,
        INDEX.replace("VGRD", "TMP"),
        INDEX.replace(":16:", ":23:"),
        INDEX.replace("12 hour", "6 hour"),
        INDEX.replace("2024080600", "2024080601"),
    ]:
        with pytest.raises(ValueError):
            hrrr.wind_range(bad, CYCLE, 12)
    with pytest.raises(ValueError):
        hrrr.sample_pair(b"", CYCLE, VALID, [39, 41], [-120])
    with pytest.raises(ValueError):
        hrrr.sample_pair(b"", CYCLE, VALID, [39], [-120])
    x, y, angle = hrrr._coordinates(np.array([38.5]), np.array([-97.5]))
    np.testing.assert_allclose([x, y, angle], 0, atol=1e-7)


def test_grid_vector_flag_and_truncation():
    def message(flag):
        section = (47).to_bytes(4, "big") + bytes([3]) + bytes(7) + bytes([0, 30]) + bytes(32) + bytes([flag])
        return b"GRIB" + bytes([0, 0, 0, 2]) + (67).to_bytes(8, "big") + section + b"7777"

    pair = message(8) * 2
    hrrr._verify_grid_vectors(pair)
    for bad in (message(8) + message(0), pair[:-1], pair + b"x", pair[:16] + bytes(51)):
        with pytest.raises(ValueError):
            hrrr._verify_grid_vectors(bad)


def test_http_cutoff_and_utc_alignment(monkeypatch):
    data = b"paired wind"
    heads = {"content-range": "bytes 12-22/2000", "last-modified": "Tue, 06 Aug 2024 06:00:00 GMT"}

    def serve(req):
        if req.url.path.endswith(".idx"):
            return httpx.Response(200, text=INDEX)
        assert req.url.path.endswith("hrrr.t00z.wrfsfcf12.grib2")
        assert req.headers["range"] == "bytes=12-22"
        return httpx.Response(206, headers=heads, content=data)

    monkeypatch.setattr(hrrr, "sample_pair", lambda *args: (np.array([2]), np.array([-3])))
    half = timezone(timedelta(hours=5, minutes=30))
    with httpx.Client(transport=httpx.MockTransport(serve)) as c:
        value = hrrr.snapshot(c, CYCLE.astimezone(half), VALID, START, [39], [-120], bucket="gcs")
        assert value.checksum == hashlib.sha256(data).hexdigest() and value.published == START
        for cycle, valid, cut in (
            (CYCLE, VALID, START - timedelta(seconds=1)),
            (CYCLE, VALID, CYCLE.replace(tzinfo=None)),
            (CYCLE, VALID + timedelta(hours=48), START),
            (CYCLE, CYCLE, START),
            (CYCLE.astimezone(half).replace(minute=0), VALID, START),
        ):
            with pytest.raises(ValueError):
                hrrr.snapshot(c, cycle, valid, cut, [39], [-120])
        heads.pop("last-modified")
        with pytest.raises(ValueError, match="publication"):
            hrrr.snapshot(c, CYCLE, VALID, START, [39], [-120])
        heads["content-range"] = "bytes 16-22/2000"
        with pytest.raises(ValueError, match="range"):
            hrrr.snapshot(c, CYCLE, VALID, START, [39], [-120])


def test_wind_archive_matches_tile_and_respects_first_publication(monkeypatch, tmp_path):
    def fake(client, cycle, valid, cutoff, lat, lon, **kwargs):
        source = hrrr.product_url(cycle, valid.hour, "gcs")
        return hrrr.WindSnapshot(cycle, valid, cutoff, source, "a" * 64, np.asarray(lat), np.asarray(lon))

    monkeypatch.setattr(hrrr, "snapshot", fake)
    start = START + timedelta(minutes=30)
    data = hrrr.grid_archive(None, CYCLE, start, 39, -120, 120, 2)
    monkeypatch.setenv("CLIMATE_FRONT_DIR", str(tmp_path))
    path = tmp_path / "forecast.npz"
    np.savez_compressed(path, **data)
    hours = [
        HazardHour(
            timestamp=start + timedelta(hours=i),
            temperature_c=22,
            humidity_pct=40,
            wind_speed_ms=4,
            wind_direction_deg=90,
            precipitation_mm_hr=3,
        )
        for i in range(2)
    ]
    fields, source = weather_fields(hours, 39, -120, 65, 120, True)
    assert fields[0]["east"][32, 32] == 39 and fields[0]["east"][0, 0] > 39
    assert fields[1]["north"][32, 32] == -120 and fields[1]["north"][50, 40] > -120
    assert fields[1]["rain"] == 3 and "point temperature" in source
    with pytest.raises(ValueError):
        weather_fields(hours, 39, -120, 65, 40, True)
    np.savez_compressed(path, **dict(data, source=[s.replace("20240806", "20240805") for s in data["source"]]))
    with pytest.raises(ValueError, match="provenance"):
        weather_fields(hours, 39, -120, 65, 120, True)
    np.savez_compressed(path, **dict(data, published=[start.isoformat(), VALID.isoformat()]))
    with pytest.raises(ValueError):
        weather_fields(hours, 39, -120, 65, 120, True)


def test_cpu_benchmark_records_raw_timings_and_requires_gpu(monkeypatch):
    monkeypatch.setattr(benchmark_front, "_cuda", lambda: (None, "test skipped"))
    b = benchmark_front.benchmark(2, 9, 2)
    assert b["skip"] == "test skipped" and b["gpu_ms"] is None
    assert len(b["samples_ms"]["cpu_ms"]) == 2 and b["max_abs_error"]["cpu_ms"] == 0
    with pytest.raises(RuntimeError):
        benchmark_front.benchmark(1, 3, 1, require_gpu=True)
    with pytest.raises(ValueError):
        benchmark_front.benchmark(repeats=0)


def test_rotating_native_comparison_excludes_warmups(monkeypatch):
    calls = []
    advance = benchmark_front.advance_ensemble

    def sample(*args, **kwargs):
        calls.append("rust" if kwargs.get("native") else "cpu")
        return advance(*args)

    monkeypatch.setattr(benchmark_front, "_cuda", lambda: (None, "offline"))
    monkeypatch.setattr(benchmark_front, "advance_ensemble", sample)
    monkeypatch.setattr(benchmark_front, "advance_batch", None)
    with pytest.raises(RuntimeError, match="Rust"):
        benchmark_front.benchmark(1, 3, 2, require_native=True)
    monkeypatch.setattr(benchmark_front, "advance_batch", object())
    out = benchmark_front.benchmark(1, 3, 2, require_native=True, interleave=True)
    assert calls == ["cpu", "cpu", "rust", "cpu", "rust", "rust", "cpu"]
    assert [len(v) for v in out["samples_ms"].values()] == [2, 2]


def test_hourly_water_fields_exact_ranges_and_one_version(monkeypatch):
    index = """1:10:d=2024080600:TMP:2 m above ground:12 hour fcst:
2:16:d=2024080600:APCP:surface:0-12 hour acc fcst:
3:22:d=2024080600:APCP:surface:11-12 hour acc fcst:
4:28:d=2024080600:REFC:surface:12 hour fcst:"""
    assert hrrr._surface_range(index, CYCLE, 12, True) == (10, 15)
    assert hrrr._surface_range(index, CYCLE, 12, False) == (22, 27)
    for bad in (index.replace("11-12", "0-12"), index + "\n" + index, index.replace("2024080600", "2024080606")):
        with pytest.raises(ValueError, match="hourly"):
            hrrr._surface_range(bad, CYCLE, 12, False)

    data = b"..........warm..total.rain.."
    versions = {10: "a", 22: "a"}

    def serve(req):
        if req.url.path.endswith(".idx"):
            return httpx.Response(200, text=index)
        a, b = map(int, req.headers["range"].split("=")[1].split("-"))
        headers = {
            "content-range": f"bytes {a}-{b}/2000",
            "last-modified": "Tue, 06 Aug 2024 06:00:00 GMT",
            "etag": versions[a],
        }
        return httpx.Response(206, headers=headers, content=data[a : b + 1])

    def sample(raw, x, y, cycle, valid, temperature):
        assert cycle == CYCLE and valid == VALID and len(x) == len(y) == 1
        assert raw == (b"warm.." if temperature else b"rain..")
        return np.array([8.6 if temperature else 2.0])

    monkeypatch.setattr(hrrr, "_sample_surface", sample)
    with httpx.Client(transport=httpx.MockTransport(serve)) as c:
        args = (c, CYCLE, VALID, START, [39], [-120])
        record = hrrr.water_forcing(*args)
        assert record.published == START
        assert record.precipitation_checksum == hashlib.sha256(b"rain..").hexdigest()
        assert record.temperature_c.item() == 8.6 and record.precipitation_mm.item() == 2
        versions[22] = "b"
        with pytest.raises(ValueError, match="changed"):
            hrrr.water_forcing(*args)
        versions[22] = ""
        with pytest.raises(ValueError, match="version"):
            hrrr.water_forcing(*args)


def test_latest_version_preserves_publication_and_expiration():
    from src.fire_risk.observation_value import ObservationVersion, latest_version

    hour = timedelta(hours=1)
    old = ObservationVersion(7, CYCLE, CYCLE)
    expired = ObservationVersion(3, START - 2 * hour, START - hour, START)
    live = ObservationVersion(4, START - hour, START)
    future = ObservationVersion(9, START - hour, VALID)
    records = [expired, future, live, old]
    assert latest_version(records, START, max_age=6 * hour) == live
    assert latest_version(records, START, processing=hour, max_age=6 * hour) == old
    assert latest_version(records, START, processing=hour, max_age=5 * hour) is None
    assert latest_version([live, future], VALID, max_age=10 * hour) == future
    assert latest_version([expired, old], START, max_age=hour) is None
    assert latest_version([], START, max_age=hour) is None
    with pytest.raises(ValueError, match="unique"):
        latest_version([live, live], START, max_age=hour)
    with pytest.raises(ValueError):
        latest_version(records, START, processing=-hour, max_age=hour)


def test_wind_and_temperature_must_be_from_same_version(monkeypatch):
    fields = (
        INDEX + "\n4:24:d=2024080600:TMP:2 m above ground:12 hour fcst:\n5:33:d=2024080600:PRESS:surface:12 hour fcst:"
    )
    monkeypatch.setattr(hrrr, "_product", lambda *args: (CYCLE, VALID, START, fields, 12, "test"))
    pairs = {12: (b"wind", START, "v1"), 24: (b"2m", START, "v1")}
    monkeypatch.setattr(hrrr, "_read_range", lambda client, url, cycle, cutoff, a, b: pairs[a])
    monkeypatch.setattr(hrrr, "sample_pair", lambda *args: (np.array([4.0]), np.array([5.0])))
    monkeypatch.setattr(hrrr, "_sample_surface", lambda *args: np.array([32.0]))
    args = (None, CYCLE, VALID, START, [39], [-120])
    result = hrrr.fire_weather(*args)
    assert result.temperature_c[0] == 32 and result.north[0] == 5 and result.published == START
    for replacement in [(b"2m", START, "v2"), (b"2m", START, ""), (b"2m", CYCLE, "v1")]:
        pairs[24] = replacement
        with pytest.raises(ValueError, match="versions"):
            hrrr.fire_weather(*args)
