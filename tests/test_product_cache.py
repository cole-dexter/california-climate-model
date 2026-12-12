"""Offline cross-request product cache and parallel scenario tests."""
from datetime import datetime, timezone
import sqlite3
from unittest.mock import Mock

import numpy as np
import pytest

from src.climate import comparisons
from src.climate.models import GeographicPoint
from src.data_ingestion import landscape, live_feeds, product_cache


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIMATE_CACHE_DIR", str(tmp_path))
    landscape._band.cache_clear()
    live_feeds._live_weather.cache_clear()
    yield
    landscape._band.cache_clear()
    live_feeds._live_weather.cache_clear()


def test_expiry_hash_and_broken_storage(tmp_path, monkeypatch):
    product_cache.write("first", b"ok", 60)
    assert product_cache.read("first") == b"ok"
    product_cache.write("old", b"wrong", -1)
    assert product_cache.read("old") is None
    with sqlite3.connect(next(tmp_path.glob("*.sqlite3"))) as db:
        db.execute("UPDATE product SET payload=?", (b"corrupt",))
    db.close()
    assert product_cache.read("first") is None
    monkeypatch.setenv("CLIMATE_CACHE_DIR", str(next(tmp_path.glob("*.sqlite3"))))
    product_cache.write("x", b"unwritable", 90)
    assert product_cache.read("x") is None


def test_live_cycle_keeps_original_retrieval_time(monkeypatch):
    now = datetime.now(timezone.utc)
    minute = int(now.timestamp() // 60)
    value = dict(fetched_at=now.isoformat(), status="live", latitude=38, longitude=-120)
    fetch = Mock(return_value=value)
    monkeypatch.setattr(live_feeds, "_provider_weather", fetch)
    live_feeds._live_weather(38, -120, 4, minute)
    live_feeds._live_weather.cache_clear()
    assert live_feeds._live_weather(38, -120, 5, minute) == value
    assert fetch.call_count == 1
    live_feeds._live_weather(38, -120, 4, minute + 1)
    assert fetch.call_count == 2


def test_terrain_key_includes_source_and_revision(monkeypatch):
    export = Mock(side_effect=lambda *a: np.ones((3, 3)))
    monkeypatch.setattr(landscape, "_export", export)

    def band(url, day):
        landscape._band.cache_clear()
        return landscape._band(url, None, day, (-121, 38, -120, 39), 3, True)

    assert np.array_equal(band("a", 2), band("a", 2))
    assert export.call_count == 1
    band("a", 3)
    band("b", 2)
    assert export.call_count == 3


def test_parallel_series_match_individual_calls_and_cache(monkeypatch):
    pt = GeographicPoint(38.3, -120.2, 80)
    targets = (("baseline", "Normal"), ("diablo_wind", "Diablo"))
    comparisons._fixed_calendar.cache_clear()
    monkeypatch.setenv("CLIMATE_COMPARISON_WORKERS", "2")
    monkeypatch.setattr(comparisons, "_pool", None)
    try:
        for h in (0, 12, 24):
            rows = comparisons.compare_at_hour(pt, targets, 9, 35, 18, h)
            for row, (scenario, label) in zip(rows, targets):
                last = comparisons._trajectory((pt, scenario, 9, 35, 18, h))[-1]
                assert row == {"scenario": scenario, "label": label, **last}
        assert comparisons._fixed_calendar.cache_info().hits == 2
    finally:
        if comparisons._pool:
            comparisons._pool.shutdown()
        comparisons._fixed_calendar.cache_clear()
