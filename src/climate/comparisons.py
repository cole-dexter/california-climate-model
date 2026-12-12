"""Bounded scenario playback cache with optional process parallelism."""
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import lru_cache
import multiprocessing
import os
from threading import Lock

from .models import GeographicPoint
from .observatory import scenario_steps

_pool = None
_lock = Lock()


def _trajectory(args):
    point, scenario, month, seed, dry, hours = args
    steps = scenario_steps(point, scenario, month, seed, dry, hours=hours)
    return tuple({**s.as_dict(), "red_flag_warning": s.indices.red_flag_warning} for s in steps)


def _workers() -> int:
    try:
        return min(4, max(1, int(os.getenv("CLIMATE_COMPARISON_WORKERS", "1"))))
    except ValueError:
        return 1


def _compare(tasks):
    global _pool
    if _workers() > 1 and not multiprocessing.current_process().daemon:
        try:
            with _lock:
                if _pool is None:
                    _pool = ProcessPoolExecutor(_workers(), mp_context=multiprocessing.get_context("spawn"))
                pool = _pool
            # Ordered map preserves scenario order independently of scheduling.
            return tuple(pool.map(_trajectory, tasks))
        except (BrokenProcessPool, OSError):
            with _lock:
                if _pool is not None:
                    _pool.shutdown(wait=False, cancel_futures=True)
                    _pool = None
    return tuple(map(_trajectory, tasks))


@lru_cache(maxsize=32)
def _fixed_calendar(lat, lon, elevation, scenarios, month, seed, dry):
    point = GeographicPoint(lat, lon, elevation)
    return _compare([(point, s, month, seed, dry, 24) for s in scenarios])


def compare_at_hour(point, targets, month, seed, dry, hour):
    """Only fixed calendar runs can be reused. Dynamic dates bypass the cache."""
    if month is None:
        results = tuple(_trajectory((point, s, month, seed, dry, hour)) for s, _ in targets)
    else:
        results = _fixed_calendar(point.latitude, point.longitude, point.elevation,
                                  tuple(s for s, _ in targets), month, seed, dry)
    return [{"scenario": s, "label": label, **trajectory[hour]}
            for (s, label), trajectory in zip(targets, results)]
