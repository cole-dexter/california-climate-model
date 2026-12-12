"""CPU-only checks of optional CUDA benchmark behavior and parity enforcement."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import benchmark_gpu as bench


def test_mask_reduction():
    masks = np.array([[[[0, 1], [1, 0]], [[1, 1], [1, 0]]]], dtype=np.uint8)
    counts, probability, totals = bench._reduce(np, masks)
    np.testing.assert_array_equal(counts, [[[1, 2], [2, 0]]])
    np.testing.assert_array_equal(probability, [[[0.5, 1], [1, 0]]])
    np.testing.assert_array_equal(totals, [[2, 3]])


def test_missing_cuda_and_cpu_only(monkeypatch):
    monkeypatch.setattr(bench, "_cuda", lambda: (None, "No CUDA device detected"))
    opts = dict(batches=2, members=15, side=7, repeats=1, seed=8)
    first = bench.benchmark(**opts)
    second = bench.benchmark(**opts, cpu_only=True)
    assert first["cuda_status"] == "skipped" and first["cuda_reason"] == "No CUDA device detected"
    assert first["cuda_median_ms"] is first["parity"] is first["numpy_over_cuda"] is None
    assert second["cuda_reason"] == "CPU only requested"
    assert first["total_burned_cells"] == second["total_burned_cells"]
    assert first["input_bytes"] == 2 * 15 * 7 * 7
    assert first["output_bytes"] == 4 * 2 * (2 * 7 * 7 + 15)
    json.dumps(first, allow_nan=False)


def test_roundtrip_includes_copies_and_synchronization(monkeypatch):
    calls = []

    def transfer(name, array):
        calls.append(name)
        return array.copy()

    stream = SimpleNamespace(synchronize=lambda: calls.append("sync"))
    cp = SimpleNamespace(
        asarray=lambda a: transfer("upload", a),
        asnumpy=lambda a: transfer("download", a),
        float32=np.float32,
        uint32=np.uint32,
        __version__="test-double",
        cuda=SimpleNamespace(get_current_stream=lambda: stream, Device=lambda: SimpleNamespace(id=0)),
    )
    monkeypatch.setattr(bench, "_cuda", lambda: (cp, None))
    report = bench.benchmark(batches=1, members=3, side=5, repeats=2)
    assert report["parity"] and report["cuda_status"] == "measured"
    # One warmup followed by two timed host-to-host passes.
    assert calls == ["upload", "download", "download", "download", "sync"] * 3
    cp.asnumpy = lambda a: a + 1
    with pytest.raises(AssertionError):
        bench.benchmark(batches=1, members=3, side=5, repeats=1)


@pytest.mark.parametrize("kwargs", [{"members": 0}, {"batches": 32, "members": 1024}, {"repeats": 0}, {"side": -3}])
def test_invalid_run_rejected_before_allocation(kwargs):
    with pytest.raises(ValueError):
        bench.benchmark(**kwargs)
