"""Time batched transport including host transfers. An absent GPU leaves the result empty."""

import json
from statistics import median
from time import perf_counter

import numpy as np

from scripts.benchmark_gpu import _cuda
from src.fire_risk.front import advance_batch, advance_ensemble


def benchmark():
    rng = np.random.default_rng(42)
    shape = (32, 121, 121)
    y, x = np.indices(shape[1:])
    phi = np.broadcast_to(np.hypot(y - 60, x - 60) - 0.5, shape)
    args = (
        phi,
        rng.uniform(0, 0.0005, shape),
        rng.uniform(-0.002, 0.002, shape),
        rng.uniform(-0.002, 0.002, shape),
        900,
    )
    reference = advance_ensemble(*args)
    cp, reason = _cuda()
    result = {"cpu_ms": None, "rust_ms": None, "gpu_ms": None, "skip": reason}
    for key, options in [("cpu_ms", {}), ("rust_ms", {"native": True}), ("gpu_ms", {"cuda": True})]:
        if (key == "gpu_ms" and cp is None) or (key == "rust_ms" and advance_batch is None):
            continue
        timings = []
        for _ in range(4):
            start = perf_counter()
            values = advance_ensemble(*args, **options)
            timings.append((perf_counter() - start) * 1000)
            np.testing.assert_allclose(values, reference, atol=1e-9, rtol=1e-9)
        result[key] = median(timings[1:])
    return result


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
