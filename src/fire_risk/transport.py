"""Standalone NumPy, optional native and CUDA ensemble transport kernels."""

import math

import numpy as np


def _upwind(xp, phi, rate, x, y, dt, steps):
    for _ in range(steps):
        a = xp.pad(phi, [(0, 0)] * (phi.ndim - 2) + [(1, 1), (1, 1)], mode="edge")
        left, right = phi - a[..., 1:-1, :-2], phi - a[..., 1:-1, 2:]
        up, down = phi - a[..., :-2, 1:-1], phi - a[..., 2:, 1:-1]
        grad = xp.sqrt(xp.maximum(0, xp.maximum(left, right)) ** 2 + xp.maximum(0, xp.maximum(up, down)) ** 2)
        drift = xp.maximum(x, 0) * left - xp.minimum(x, 0) * right + xp.maximum(y, 0) * up - xp.minimum(y, 0) * down
        phi = phi - dt * (rate * grad + xp.maximum(0, drift))
    return phi


try:
    from _ca_climate_core import advance_batch
except ImportError:
    advance_batch = None


def advance_ensemble(phi, rate, x, y, seconds, *, cuda=False, native=False, fused=True):
    """Advance a batch of independent fronts under fixed rates. GPU is explicit."""
    arrays = [np.asarray(a, dtype=np.float64) for a in (phi, rate, x, y)]
    phi, rate, x, y = arrays
    if (
        phi.ndim != 3
        or not phi.size
        or not math.isfinite(seconds)
        or seconds <= 0
        or any(a.shape != phi.shape or not np.isfinite(a).all() for a in arrays)
        or rate.min() < 0
    ):
        raise ValueError("Expected finite, matching member x row x column arrays")
    steps = max(1, math.ceil(seconds * np.max(2 * rate + abs(x) + abs(y)) / 0.8))
    if native:
        if cuda or phi.shape[1] != phi.shape[2]:
            raise ValueError("Rust requires square grids and CPU mode")
        if advance_batch is None:
            raise RuntimeError("Rebuild the Rust extension for ensemble support")
        data = advance_batch(*(a.tobytes() for a in arrays), phi.shape[1], seconds / steps, steps)
        return np.frombuffer(data, dtype=np.float64).reshape(phi.shape).copy()
    if cuda:
        import cupy as cp

        if fused:
            return _cuda_batch(cp, arrays, seconds / steps, steps)
        return cp.asnumpy(_upwind(cp, *(cp.asarray(a) for a in arrays), seconds / steps, steps))
    return _upwind(np, *arrays, seconds / steps, steps)


def _cuda_batch(cp, arrays, dt, steps):
    """One thread per cell. Each step reads one plane and writes a separate buffer."""
    kernel = cp.RawKernel(
        r"""
    extern "C" __global__ void transport(
        const double* phi, const double* rate, const double* vx, const double* vy,
        double* next, const long long n, const int height, const int width, const double dt
    ) {
        const long long k = (long long)blockIdx.x * blockDim.x + threadIdx.x;
        if (k >= n) return;
        const int col = k % width;
        const int row = (k / width) % height;
        const double p = phi[k];
        const double l = col == 0 ? 0.0 : p - phi[k-1];
        const double r = col+1 == width ? 0.0 : p - phi[k+1];
        const double u = row == 0 ? 0.0 : p - phi[k-width];
        const double d = row+1 == height ? 0.0 : p - phi[k+width];
        const double gx = fmax(0.,fmax(l,r)), gy = fmax(0.,fmax(u,d));
        const double drift = fmax(vx[k],0.)*l - fmin(vx[k],0.)*r +
                             fmax(vy[k],0.)*u - fmin(vy[k],0.)*d;
        next[k] = p - dt*(rate[k]*sqrt(gx*gx+gy*gy) + fmax(drift,0.));
    }
    """,
        "transport",
    )
    phi, rate, x, y = [cp.asarray(a, order="C") for a in arrays]
    other = cp.empty_like(phi)
    dims = (np.int64(phi.size), np.int32(phi.shape[1]), np.int32(phi.shape[2]), np.float64(dt))
    for _ in range(steps):
        kernel(((phi.size + 255) // 256,), (256,), (phi, rate, x, y, other, *dims))
        phi, other = other, phi
    return cp.asnumpy(phi)
