"""Experimental north-up front. Distances in cells, times in seconds, winds earth-relative m/s."""

import math

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter

from ..climate.models import AtmosphericConditions
from .fire_indices import calculate_rothermel_spread

try:
    from _ca_climate_core import advance_front
except ImportError:
    advance_front = None


def advance(phi, rate, x, y, seconds, native=True):
    """Upwind normal expansion plus positive projected drift, with a CFL bound."""
    steps = max(1, math.ceil(seconds * np.max(2 * rate + abs(x) + abs(y)) / 0.8))
    dt = seconds / steps
    if native and advance_front is not None:
        return np.asarray(advance_front(*(a.ravel().tolist() for a in (phi, rate, x, y)), len(phi), dt, steps)).reshape(
            phi.shape
        )
    return _upwind(np, phi, rate, x, y, dt, steps)


def _upwind(xp, phi, rate, x, y, dt, steps):
    for _ in range(steps):
        a = xp.pad(phi, [(0, 0)] * (phi.ndim - 2) + [(1, 1), (1, 1)], mode="edge")
        left, right = phi - a[..., 1:-1, :-2], phi - a[..., 1:-1, 2:]
        up, down = phi - a[..., :-2, 1:-1], phi - a[..., 2:, 1:-1]
        grad = xp.sqrt(xp.maximum(0, xp.maximum(left, right)) ** 2 + xp.maximum(0, xp.maximum(up, down)) ** 2)
        drift = xp.maximum(x, 0) * left - xp.minimum(x, 0) * right + xp.maximum(y, 0) * up - xp.minimum(y, 0) * down
        phi = phi - dt * (rate * grad + xp.maximum(0, drift))
    return phi


def spread(
    point,
    grid,
    cell,
    weather,
    *,
    dead=6.0,
    live=80.0,
    starts=None,
    barriers=None,
    urban=None,
    stress=0.0,
    spotting=False,
    feedback=False,
    seed=42,
    native=True,
):
    """Each forcing dictionary covers one hour. Fields may be scalar or registered 2D arrays."""
    z = grid.elevation_m
    n = len(z)
    if (
        z.shape != (n, n)
        or grid.vegetation.shape != z.shape
        or not 3 <= n <= 201
        or not 30 <= cell <= 1000
        or not np.isfinite(z).all()
    ):
        raise ValueError("Need a square, finite terrain grid")

    def field(value, low, high):
        arr = np.broadcast_to(np.asarray(value, float), z.shape)
        if not np.isfinite(arr).all() or arr.min() < low or arr.max() > high:
            raise ValueError("Invalid forcing or landscape value")
        return arr

    dead = field(dead, 1, 100)
    live = field(live, 10, 400)
    stress = field(stress, 0, 1)
    fuel = grid.vegetation.astype(object)
    if urban is not None:
        fuel[(field(urban, 0, 1) > 0) & ~np.isin(fuel, [None, "nonburnable"])] = "interface"
    if barriers is not None:
        fuel[field(barriers, 0, 1) > 0] = "nonburnable"
    burn = (fuel != None) & (fuel != "nonburnable")  # noqa: E711
    if starts is None:
        starts = np.zeros_like(burn)
        starts[n // 2, n // 2] = True
    starts = np.asarray(starts, bool)
    if starts.shape != burn.shape or not starts.any() or (starts & ~burn).any():
        raise ValueError("Ignition requires burnable fuel at every start")
    phi = distance_transform_edt(~starts) - 0.5
    arrival = np.where(starts, 0.0, np.inf)
    sy, sx = np.gradient(z, cell)
    rng = np.random.default_rng(seed)
    history = []
    ember_count = 0
    outside = 0
    speeds = np.array([0.0, 3.0, 6.0, 10.0, 15.0, 22.0, 32.0, 50.0])
    groups = [(kind, fuel == kind) for kind in sorted(set(fuel[burn]))]
    for hour, w in enumerate(weather):
        east = field(w["east"], -150, 150)
        south = -field(w["north"], -150, 150)
        temp = field(w["temperature"], -90, 65)
        rh = field(w["humidity"], 0, 100)
        rain = field(w.get("rain", 0), 0, 1000)
        if feedback:
            heat = gaussian_filter(np.exp(-np.maximum(0, hour * 3600 - arrival) / 1800) * np.isfinite(arrival), 2)
            iy, ix = np.gradient(heat)
            east, south = east + 6 * ix, south + 6 * iy
        speed = np.hypot(east, south)
        norm = np.maximum(speed, 0.01)
        grade = np.clip((east * sx + south * sy) / norm, -0.4, 0.4)
        local = speed * (1 + 0.65 * grade)
        head, base, intensity = [np.zeros_like(z, float) for _ in range(3)]
        crown = np.zeros_like(burn)
        for kind, index in groups:
            table = []
            for v in speeds:
                cond = AtmosphericConditions(
                    float(temp[index].mean()),
                    float(rh[index].mean()),
                    1013,
                    float(v),
                    0.0,
                    float(rain[index].mean()),
                    0.0,
                    16.0,
                    0.0,
                )
                result = calculate_rothermel_spread(
                    point,
                    cond,
                    "grassland" if kind == "interface" else kind,
                    float(dead[index].mean()),
                    slope_deg=0,
                    time_hours=1,
                    live_fuel_moisture_pct=float(live[index].mean()),
                    include_perimeter=False,
                )
                table.append(
                    [
                        result["spread_rate_ms"],
                        result["flank_spread_rate_ms"],
                        result["byram_intensity_kw_m"],
                        result["crown_fire_type"] in ("passive_crown", "active_crown"),
                    ]
                )
            for arr, values in zip((head, base, intensity, crown), zip(*table)):
                val = np.interp(local[index], speeds, values)
                arr[index] = val >= 0.5 if arr is crown else val
        factor = np.clip(np.exp(-0.035 * (dead - 6)) * (1 + 0.3 * stress), 0.1, 1.5)
        factor[fuel == "interface"] *= 0.35
        isotropic = base * factor / cell
        drift = np.maximum(0.0, head - base) * factor / cell
        x = drift * east / norm + isotropic * np.clip(sx, -0.5, 0.5)
        y = drift * south / norm + isotropic * np.clip(sy, -0.5, 0.5)
        for q in range(4):
            now = hour * 3600 + 900 * q
            old = phi
            phi = advance(phi, isotropic, x, y, 900, native)
            crossed = (phi <= 0) & (old > 0)
            arrival[crossed] = now + 900 * old[crossed] / (old[crossed] - phi[crossed])
            if spotting:
                candidates = np.argwhere((arrival >= now) & (arrival < now + 900) & (intensity >= 1500) & (speed >= 4))
                if len(candidates):
                    for i, j in candidates[rng.choice(len(candidates), min(32, len(candidates)), replace=False)]:
                        flight = min(480, rng.lognormal(4.4, 0.7))
                        if arrival[i, j] + flight + 180 > now + 900:
                            continue
                        angle = np.arctan2(south[i, j], east[i, j]) + rng.normal(0, 0.17)
                        distance = min(8000, 0.8 * speed[i, j] * flight) / cell
                        a, b = round(i + distance * np.sin(angle)), round(j + distance * np.cos(angle))
                        if not (0 <= a < n and 0 <= b < n):
                            outside += 1
                            continue
                        if (
                            burn[a, b]
                            and phi[a, b] > 0
                            and rng.random() < 0.4 * np.exp(-dead[a, b] / 15)
                        ):
                            phi = np.minimum(
                                phi, distance_transform_edt(~((np.arange(n)[:, None] == a) & (np.arange(n) == b))) - 0.5
                            )
                            arrival[a, b] = now + 900
                            ember_count += 1
        age = np.maximum(0, (hour + 1) * 3600 - arrival)
        history.append(
            dict(
                hour=hour + 1,
                cells=int(np.isfinite(arrival).sum()),
                spots=ember_count,
                off_grid_landings=outside,
                crown_cells=int(((arrival >= hour * 3600) & np.isfinite(arrival) & crown).sum()),
                consumed_equivalent_cells=float((1 - np.exp(-age / 1800)).sum()),
            )
        )
        target = np.clip(2 + 0.18 * rh - 0.06 * (temp - 20) + rain * 4, 2, 40)
        dead = target + (dead - target) * np.exp(-1)
        live = live + (0.0083) * (50 + 3 * target - live)
    if not history:
        raise ValueError("No forcing")
    return arrival, history


try:
    from _ca_climate_core import advance_batch
except ImportError:
    advance_batch = None


def advance_ensemble(phi, rate, x, y, seconds, *, cuda=False, native=False):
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

        return cp.asnumpy(_upwind(cp, *(cp.asarray(a) for a in arrays), seconds / steps, steps))
    return _upwind(np, *arrays, seconds / steps, steps)
