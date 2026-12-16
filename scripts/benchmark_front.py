"""Reproducible ensemble transport timings including host-to-device transfers."""

import argparse
import json
import os
import platform
from statistics import median
from time import perf_counter

import numpy as np

from scripts.benchmark_gpu import _cuda
from src.fire_risk.transport import advance_batch, advance_ensemble


def benchmark(members=32, side=121, repeats=5, *, require_gpu=False, require_native=False, interleave=False):
    if not 1 <= members <= 256 or not 3 <= side <= 401 or members * side * side > 5_000_000 or not 1 <= repeats <= 30:
        raise ValueError("Invalid benchmark dimensions or repetitions")
    rng = np.random.default_rng(42)
    shape = (members, side, side)
    y, x = np.indices(shape[1:])
    phi = np.broadcast_to(np.hypot(y - side // 2, x - side // 2) - 0.5, shape)
    args = (
        phi,
        rng.uniform(0, 0.0005, shape),
        rng.uniform(-0.002, 0.002, shape),
        rng.uniform(-0.002, 0.002, shape),
        900,
    )
    cp, reason = _cuda()
    if require_gpu and cp is None:
        raise RuntimeError(reason)
    if require_native and advance_batch is None:
        raise RuntimeError("The matching Rust extension is required")
    reference = advance_ensemble(*args)
    result = dict(
        members=members,
        side=side,
        repeats=repeats,
        cpu_ms=None,
        rust_ms=None,
        gpu_ms=None,
        vector_gpu_ms=None,
        skip=reason,
        max_abs_error={},
        samples_ms={},
        numpy=np.__version__,
        python=platform.python_version(),
        seed=42,
        rayon_threads_requested=os.getenv("RAYON_NUM_THREADS"),
        interleaved=interleave,
        reference_sum=float(reference.sum()),
    )
    if cp is not None:
        props = cp.cuda.runtime.getDeviceProperties(cp.cuda.Device().id)
        name = props["name"]
        result.update(
            device=name.decode() if isinstance(name, bytes) else str(name),
            cupy=cp.__version__,
            cuda_runtime=cp.cuda.runtime.runtimeGetVersion(),
            cuda_driver=cp.cuda.runtime.driverGetVersion(),
        )
    methods = {"cpu_ms": {}}
    if advance_batch is not None:
        methods["rust_ms"] = {"native": True}
    if cp is not None:
        methods.update(vector_gpu_ms={"cuda": True, "fused": False}, gpu_ms={"cuda": True})
    keys = list(methods)
    if interleave:
        # One warm-up per backend, then rotate the first method on every timed round.
        order = keys + [keys[(i + j) % len(keys)] for i in range(repeats) for j in range(len(keys))]
    else:
        order = [key for key in keys for _ in range(1 + repeats)]
    timings = {k: [] for k in keys}
    for key in order:
        options = methods[key]
        start = perf_counter()
        values = advance_ensemble(*args, **options)
        if options.get("cuda"):
            cp.cuda.get_current_stream().synchronize()
        timings[key].append((perf_counter() - start) * 1000)
        error = float(np.max(np.abs(values - reference)))
        np.testing.assert_allclose(values, reference, atol=1e-9, rtol=1e-9)
        result["max_abs_error"][key] = max(result["max_abs_error"].get(key, 0.0), error)
        del values
    for key in keys:
        result[key] = median(timings[key][1:])
        result["samples_ms"][key] = timings[key][1:]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="store_true")
    parser.add_argument("--require-gpu", action="store_true")
    parser.add_argument("--require-native", action="store_true")
    parser.add_argument("--interleave", action="store_true", help="Rotate backend order across timing rounds")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    cases = [(1, 65), (5, 65), (32, 121), (128, 121), (64, 201)] if args.suite else [(32, 121)]
    results = [
        benchmark(
            n,
            s,
            args.repeats,
            require_gpu=args.require_gpu,
            require_native=args.require_native,
            interleave=args.interleave,
        )
        for n, s in cases
    ]
    print(json.dumps(results if args.suite else results[0], indent=2, allow_nan=False))
