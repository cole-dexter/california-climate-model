"""Experimental monotone front update from local elliptical spread velocities."""

import math

import numpy as np

try:
    from _ca_climate_core import advance_ellipse
except ImportError:
    advance_ellipse = None

DIRECTIONS = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]


def advance(phi, center_x, center_y, major_x, major_y, minor_x, minor_y, seconds, *, native=True):
    """Maximize the upwind derivative over 16 ellipse velocities and rest.

    The six velocity components are in cells/second. Axes are semi-axes.
    Including rest forbids unburning even when wind or slope strongly biases spread.
    """
    arrays = [np.asarray(a, float) for a in (phi, center_x, center_y, major_x, major_y, minor_x, minor_y)]
    phi, cx, cy, ax, ay, bx, by = arrays
    if (
        phi.ndim != 2
        or len(phi) != phi.shape[1]
        or not 3 <= len(phi) <= 201
        or not all(a.shape == phi.shape and np.isfinite(a).all() for a in arrays)
        or not 0 < seconds <= 3600
    ):
        raise ValueError("Expected finite square fields and a positive time step")
    # Bound the 1-norm of every velocity, including oblique ellipse axes.
    bound = abs(cx) + abs(cy) + np.hypot(ax, bx) + np.hypot(ay, by)
    if not (seconds * bound <= 0.8 * 2048).all():
        raise ValueError("Time step exceeds the integration limit")
    steps = max(1, math.ceil(float(seconds * bound.max()) / 0.8))
    dt = seconds / steps
    if native and advance_ellipse is not None:
        raw = advance_ellipse(np.stack(arrays).tobytes(), len(phi), dt, steps)
        return np.frombuffer(raw, dtype=np.float64).reshape(phi.shape).copy()
    velocities = [(cx + u * ax + v * bx, cy + u * ay + v * by) for u, v in DIRECTIONS]
    for _ in range(steps):
        z = np.pad(phi, 1, mode="edge")
        left, r = phi - z[1:-1, :-2], phi - z[1:-1, 2:]
        up, down = phi - z[:-2, 1:-1], phi - z[2:, 1:-1]
        best = np.zeros_like(phi)
        for x, y in velocities:
            derivative = (
                np.maximum(x, 0) * left - np.minimum(x, 0) * r + np.maximum(y, 0) * up - np.minimum(y, 0) * down
            )
            np.maximum(best, derivative, out=best)
        phi = phi - dt * best
    return phi
