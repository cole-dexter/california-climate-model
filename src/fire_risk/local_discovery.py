"""Experimental local discovery forecasts with shared training and inference transforms.

The unit is a fixed 20 km California Albers square. The event is a recorded
wildfire discovery in the square. It is neither an ignition timestamp nor fire
arrival at a particular building. The monitor dispatch code never calls this module.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

from ..data_ingestion.blend import KEYS, MISSING

PACIFIC = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc
TILE_METERS = 20000
SITE_LIMIT_M = 60000

FIXED = (
    "x_km",
    "y_km",
    "area_km2",
    "height_m",
    "relief_m",
    "built",
    "forest",
    "shrub",
    "grass",
    "farm",
    "road",
    "water",
    "prior",
    "nearby_prior",
    "summer_share",
)
CALENDAR = FIXED + ("season_sin", "season_cos", "local_hour", "weekend", "july_4")
DYNAMIC = (
    "temp_c",
    "vpd_kpa",
    "wind_ms",
    "gust_ms",
    "eastward",
    "northward",
    "precip_pct",
    "rain_mm",
    "thunder_pct",
    "dry_thunder",
    "peak_temp",
    "peak_vpd",
    "peak_wind",
    "peak_thunder",
    "daily_rain",
    "min_vpd",
    "station_height_delta",
)
FEATURES = CALENDAR + DYNAMIC


def tile_id(x_m, y_m):
    """Index from southwest corner of a 1,000 by 1,200 km frame."""
    x, y = x_m // TILE_METERS + 20, y_m // TILE_METERS + 35
    if not (0 <= x < 50 and 0 <= y < 60):
        return None
    return int(y * 50 + x)


def tile_corner(tile):
    return ((int(tile) % 50 - 20) * TILE_METERS, (int(tile) // 50 - 35) * TILE_METERS)


def intervals(day: date):
    start = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    return [start + timedelta(hours=h) for h in range(0, 24, 3)]


def calendar(days):
    """Features for midpoints in local civil time. Durations are in UTC."""
    features = []
    for day in days:
        single = []
        for start in intervals(day):
            local = (start + timedelta(minutes=90)).astimezone(PACIFIC)
            phase = (local.timetuple().tm_yday - 1) * (2 * np.pi / 365.25)
            single.append(
                (
                    np.sin(phase),
                    np.cos(phase),
                    local.hour,
                    int(local.weekday() >= 5),
                    int(local.month == 7 and local.day == 4),
                )
            )
        features.append(single)
    return np.asarray(features, dtype=np.float32)


def weather(raw, height_delta):
    """NBS forecast hour 6 or 30 through +24. T03, P06 and Q06 are ending intervals."""
    if raw.ndim != 3 or raw.shape[1:] != (len(KEYS), 9):
        raise ValueError("Expected nine NBS forecast endpoints per site-day")
    tmp, dew, speed, gust, direction, pop, amount, thunder = raw.astype(np.float32).transpose(1, 0, 2)
    if any(
        (v == MISSING).any() or not np.isfinite(v).all()
        for v in (tmp, dew, speed, gust, direction, pop[:, 2::2], amount[:, 2::2], thunder[:, 1:])
    ):
        raise ValueError("Incomplete forecast")

    def mid(v):
        return (v[:, :-1] + v[:, 1:]) * 0.5

    def repeat(v):
        return np.broadcast_to(v[:, None], (len(tmp), 8))

    def vapor(t):
        return 0.6108 * np.exp(17.27 * t / (t + 237.3))

    temp = (mid(tmp) - 32) * (5 / 9)
    dewpoint = (mid(dew) - 32) * (5 / 9)
    vpd = np.maximum(0, vapor(temp) - vapor(dewpoint))
    wind = mid(speed) * 0.514444
    angle = np.deg2rad(direction * 10)
    u = -mid(speed * np.sin(angle)) * 0.514444
    v = -mid(speed * np.cos(angle)) * 0.514444
    gust_ms = mid(gust) * 0.514444
    chance = np.repeat(pop[:, 2::2], 2, axis=1)
    rain = amount[:, 2::2] * 0.254
    mm = np.repeat(rain, 2, axis=1)
    thunder = thunder[:, 1:]
    result = np.stack(
        (
            temp,
            vpd,
            wind,
            gust_ms,
            u,
            v,
            chance,
            mm,
            thunder,
            thunder * (1 - chance / 100),
            repeat(temp.max(axis=1)),
            repeat(vpd.max(axis=1)),
            repeat(wind.max(axis=1)),
            repeat(thunder.max(axis=1)),
            repeat(rain.sum(axis=1)),
            repeat(vpd.min(axis=1)),
            repeat(np.asarray(height_delta, dtype=np.float32)),
        ),
        axis=2,
    )
    if not np.isfinite(result).all():
        raise ValueError("Non-finite NBS data")
    return result


def design(fixed, dates, dynamic=None):
    """Stack one row per 3-hour interval, retaining time order within each tile-day."""
    if fixed.shape != (len(dates), len(FIXED)) or dates.shape[1:] != (8, len(CALENDAR) - len(FIXED)):
        raise ValueError("Inconsistent forecast dimensions")
    result = np.empty((len(fixed), 8, len(CALENDAR if dynamic is None else FEATURES)), dtype=np.float32)
    result[:, :, : len(FIXED)] = fixed[:, None, :]
    result[:, :, len(FIXED) : len(CALENDAR)] = dates
    if dynamic is not None:
        result[:, :, len(CALENDAR) :] = dynamic
    if not np.isfinite(result).all():
        raise ValueError("Missing feature")
    return result.reshape(len(fixed) * 8, -1)


try:
    from _ca_climate_core import DiscoveryForest
except ImportError:
    DiscoveryForest = None


class Forest:
    """Checked pre-order splits. The Python and optional Rust paths both use float64 comparisons."""

    def __init__(self, model):
        columns = len(model["features"])
        if not 1 <= columns <= 64 or not 1 <= len(model["trees"]) <= 512:
            raise ValueError("Invalid forest dimensions")
        self.columns = columns
        self.trees = []
        for tree in model["trees"]:
            if not 1 <= len(tree) <= 255:
                raise ValueError("Invalid tree depth")
            result = []
            for i, node in enumerate(tree):
                if len(node) == 1:
                    result.append((-1, float(node[0]), 0, 0))
                elif len(node) == 4:
                    f, v, left, right = node
                    if (
                        any(type(k) is not int for k in (f, left, right))
                        or not 0 <= f < columns
                        or not i < left < len(tree)
                        or not i < right < len(tree)
                    ):
                        raise ValueError("Invalid tree split")
                    result.append((f, float(v), left, right))
                else:
                    raise ValueError("Invalid tree layout")
                if not np.isfinite(result[-1][1]):
                    raise ValueError("Non-finite tree value")
            self.trees.append(result)
        self.native = DiscoveryForest(self.trees, columns) if DiscoveryForest else None

    def predict(self, x, *, native=True):
        if x.ndim != 2 or x.shape[1] != self.columns or not np.isfinite(x).all():
            raise ValueError("Features do not match local model")
        x = np.ascontiguousarray(x, dtype=np.float64)
        if native and self.native is not None and len(x):
            return np.concatenate([self.native.predict(x[i : i + 262144].tobytes()) for i in range(0, len(x), 262144)])
        result = np.zeros(len(x), dtype=np.float64)
        # A 3 × 3 neighborhood has 72 rows. Walking small batches directly
        # avoids thousands of tiny allocations in the array implementation.
        if len(x) <= 144:
            for i, row in enumerate(x.tolist()):
                total = 0.0
                for tree in self.trees:
                    f, v, yes, no = tree[0]
                    while f >= 0:
                        f, v, yes, no = tree[yes if row[f] <= v else no]
                    total += v
                result[i] = total
        else:
            for tree in self.trees:
                idx = np.zeros(len(x), dtype=np.int32)
                for n, (feature, cut, left, right) in enumerate(tree):
                    if feature < 0:
                        continue
                    selected = np.flatnonzero(idx == n)
                    idx[selected] = np.where(x[selected, feature] <= cut, left, right)
                result += np.asarray([t[1] for t in tree])[idx]
        if not np.isfinite(result).all():
            raise ValueError("Non-finite forecast")
        return result


def tree_sum(x, model, *, native=True):
    return Forest(model).predict(x, native=native)


def probabilities(log_rates, calibration):
    """Adjust the total intensity without changing its within-day proportions."""
    rates = np.exp(np.asarray(log_rates, dtype=np.float64).reshape(-1, 8))
    total = rates.sum(axis=1)
    bias, power = calibration
    intensity = np.exp(bias + power * np.log(total))
    hourly_group = rates * (intensity / total)[:, None]
    if not np.isfinite(hourly_group).all():
        raise ValueError("Invalid forecast intensity")
    return -np.expm1(-intensity), hourly_group


def hourly_probabilities(intensity, fractions):
    """Split a 3 h interval using the fitted historical timing profile."""
    shares = np.asarray(fractions, dtype=float)
    if (
        shares.shape != (8, 3)
        or not np.isfinite(shares).all()
        or np.any(shares < 0)
        or not np.allclose(shares.sum(axis=1), 1)
    ):
        raise ValueError("Invalid historical hour shares")
    return -np.expm1(-(intensity[:, :, None] * shares).reshape(-1, 24))
