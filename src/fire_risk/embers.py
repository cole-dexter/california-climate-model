"""Optional wind-following ember scenarios on the front's north-up lattice."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

try:
    from _ca_climate_core import trace_embers
except ImportError:
    trace_embers = None


def _trace(east, south, cell, step, flight):
    row, col, seconds, angle, remaining = flight
    n = len(east)
    cosine, sine = math.cos(angle), math.sin(angle)

    def velocity(i, j):
        i = min(max(i, 0.0), n - 1)
        j = min(max(j, 0.0), n - 1)
        a, b = min(int(i), n - 2), min(int(j), n - 2)
        u, v = i - a, j - b

        def linear(grid):
            return (1 - u) * ((1 - v) * grid[a, b] + v * grid[a, b + 1]) + u * (
                (1 - v) * grid[a + 1, b] + v * grid[a + 1, b + 1]
            )

        x, y = linear(east), linear(south)
        return 0.8 * (sine * x + cosine * y), 0.8 * (cosine * x - sine * y)

    while seconds > 0 and remaining > 0:
        dt = min(step, seconds)
        dy, dx = velocity(row, col)
        dy, dx = velocity(row + dy * dt / (2 * cell), col + dx * dt / (2 * cell))
        speed = math.hypot(dy, dx)
        if speed == 0:
            break
        distance = min(remaining, dt * speed)
        row += dy * distance / (speed * cell)
        col += dx * distance / (speed * cell)
        remaining -= distance
        seconds -= dt
        if not (-0.5 <= row < n - 0.5 and -0.5 <= col < n - 0.5):
            break
    return row, col, remaining


def trace(east, south, cell, flights, *, native=True):
    """Midpoint integration with at most 15 seconds and half a cell per step.

    Flights supply row, column, exposure seconds, fixed angular bias (radians)
    and remaining path budget (m). Exit is absorbing, including on curved paths.
    Grid-edge winds extend to the boundary of the outer half cell.
    """
    east, south = np.asarray(east, float), np.asarray(south, float)
    f = np.asarray(flights, float)
    if (
        east.ndim != 2
        or not 3 <= len(east) <= 201
        or east.shape[1] != len(east)
        or south.shape != east.shape
        or not 30 <= cell <= 1000
        or not (np.hypot(east, south) <= 300).all()
        or f.ndim != 2
        or f.shape[1] != 5
        or not 1 <= len(f) <= 4096
        or not np.isfinite(f).all()
        or (f[:, :2] < -0.5).any()
        or (f[:, :2] >= len(east) - 0.5).any()
        or (f[:, 2] < 0).any()
        or (f[:, 2] > 480).any()
        or (f[:, 4] < 0).any()
        or (f[:, 4] > 8000).any()
    ):
        raise ValueError("Invalid ember field or flight")
    if native and trace_embers is not None:
        return trace_embers(east.tobytes(), south.tobytes(), len(east), cell, f.tolist())
    step = min(15.0, 0.5 * cell / max(0.8 * np.hypot(east, south).max(), 0.01))
    return [_trace(east, south, cell, step, row) for row in f.tolist()]


@dataclass
class Ember:
    row: float
    col: float
    launched: float
    landing: float
    angle: float
    draw: float
    remaining: float = 8000.0


def propagate(cloud, start, end, east, south, cell, burn, available, dead, native):
    """Carry flight and 180 s of ignition delay across weather and solver steps.

    A landing that succeeds becomes a new front at the end of this step.
    Only the current wind is used. No future weather is sampled.
    """
    flights = [
        (e.row, e.col, max(0, min(end, e.landing) - max(start, e.launched)), e.angle, e.remaining) for e in cloud
    ]
    pending = []
    ignitions = np.zeros_like(burn)
    outside = 0
    n = len(burn)
    if flights:
        results = trace(east, south, cell, flights, native=native)
        if len(results) != len(cloud):
            raise ValueError("Incomplete ember trajectories")
        for e, (row, col, remaining) in zip(cloud, results):
            i, j = math.floor(row + 0.5), math.floor(col + 0.5)
            if not (0 <= i < n and 0 <= j < n):
                outside += 1
            elif e.landing + 180 > end:
                e.row, e.col, e.remaining = row, col, remaining
                pending.append(e)
            elif burn[i, j] and available[i, j] and e.draw < 0.4 * math.exp(-dead[i, j] / 15):
                ignitions[i, j] = True
    return pending, ignitions, outside
