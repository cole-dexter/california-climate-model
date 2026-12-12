"""Compare host-to-host ensemble mask reduction with NumPy and optional CuPy CUDA."""

from __future__ import annotations

import argparse
import json
from statistics import median
from time import perf_counter_ns

import numpy as np


def _cuda():
    """Skip missing optional hardware and drivers. Keep compute failures visible."""
    try:
        import cupy as cp
    except (ImportError, OSError) as exc:
        return None, f"CuPy unavailable ({type(exc).__name__})"
    try:
        if cp.cuda.runtime.is_hip:
            return None, "CUDA backend required"
        if cp.cuda.runtime.getDeviceCount() < 1:
            return None, "No CUDA device detected"
        cp.cuda.Device().synchronize()
    except (OSError, RuntimeError, cp.cuda.runtime.CUDARuntimeError) as exc:
        return None, f"CUDA unavailable ({exc})"
    return cp, None


def _reduce(xp, masks):
    """Member counts per cell, probabilities per cell, burned cells per member."""
    counts = masks.sum(axis=1, dtype=xp.uint32)
    probabilities = counts.astype(xp.float32) / xp.float32(masks.shape[1])
    totals = masks.sum(axis=(2, 3), dtype=xp.uint32)
    return counts, probabilities, totals


def _roundtrip(cp, masks):
    device_masks = cp.asarray(masks)
    result = tuple(cp.asnumpy(x) for x in _reduce(cp, device_masks))
    cp.cuda.get_current_stream().synchronize()
    return result


def _verify(expected, actual):
    np.testing.assert_array_equal(actual[0], expected[0])
    np.testing.assert_allclose(actual[1], expected[1], rtol=1e-6, atol=0)
    np.testing.assert_array_equal(actual[2], expected[2])


def _measure(run, repeats):
    durations = []
    for _ in range(repeats):
        start = perf_counter_ns()
        result = run()
        durations.append((perf_counter_ns() - start) / 1e6)
    return result, median(durations)


def benchmark(*, batches=4, members=512, side=121, repeats=5, seed=42, cpu_only=False):
    """Time reduction only, starting and ending with arrays on the host."""
    if not (1 <= batches <= 32 and 1 <= members <= 1024 and 1 <= side <= 121 and 1 <= repeats <= 100 and seed >= 0):
        raise ValueError("Expected 1–32 batches, 1–1024 members, side 1–121, 1–100 repeats and nonnegative seed")
    if batches * members * side**2 > 256 * 1024**2:
        raise ValueError("Mask input exceeds the benchmark's 256 MiB limit")
    rng = np.random.default_rng(seed)
    masks = rng.integers(0, 2, (batches, members, side, side), dtype=np.uint8)
    _reduce(np, masks)  # Untimed warm-up.
    expected, cpu_ms = _measure(lambda: _reduce(np, masks), repeats)
    report = dict(
        workload="synthetic binary mask reduction",
        shape=list(masks.shape),
        seed=seed,
        repeats=repeats,
        input_bytes=masks.nbytes,
        output_bytes=sum(x.nbytes for x in expected),
        total_burned_cells=int(expected[0].sum()),
        numpy_version=np.__version__,
        numpy_median_ms=cpu_ms,
        cuda_status="skipped",
        cuda_reason=None,
        cuda_median_ms=None,
        numpy_over_cuda=None,
        parity=None,
    )
    cp, reason = (None, "CPU only requested") if cpu_only else _cuda()
    if cp is None:
        report["cuda_reason"] = reason
        return report
    _verify(expected, _roundtrip(cp, masks))  # Untimed initialization and compilation.
    actual, gpu_ms = _measure(lambda: _roundtrip(cp, masks), repeats)
    _verify(expected, actual)
    report.update(
        cuda_status="measured",
        cuda_median_ms=gpu_ms,
        numpy_over_cuda=cpu_ms / gpu_ms,
        cupy_version=cp.__version__,
        cuda_device=int(cp.cuda.Device().id),
        parity=True,
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", type=int, default=4)
    parser.add_argument("--members", type=int, default=512)
    parser.add_argument("--side", type=int, default=121)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cpu-only", action="store_true")
    try:
        result = benchmark(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
