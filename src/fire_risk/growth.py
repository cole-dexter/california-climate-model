"""Experimental mapped-fire continuation. Masks share a projected, square-cell grid."""

import numpy as np
from scipy.ndimage import binary_erosion, distance_transform_edt


def features(before, current, elapsed, horizon, month, east, north):
    a, b = np.asarray(before, bool), np.asarray(current, bool)
    if a.ndim != 2 or a.shape != b.shape or not a.any() or not b.any() or min(elapsed, horizon) <= 0:
        raise ValueError("Need two nonempty registered footprints and positive intervals")
    return [
        np.log(b.sum()),
        np.log(b.sum() / a.sum()) / elapsed,
        (b & ~a).sum() / b.sum(),
        (a & ~b).sum() / a.sum(),
        (b & ~binary_erosion(b)).sum() / np.sqrt(b.sum()),
        elapsed,
        horizon,
        month,
        east,
        north,
    ]


def buffer_to_area(current, cells):
    """Grow uniformly, keeping equidistant boundary cells together."""
    mask = np.asarray(current, bool)
    if not mask.any() or not np.isfinite(cells) or cells < 0:
        raise ValueError("Invalid footprint or area")
    target = min(mask.size, round(cells))
    if target <= mask.sum():
        return mask.copy()
    d = distance_transform_edt(~mask)
    cutoff = np.partition(d.ravel(), target - 1)[target - 1]
    above = d <= cutoff
    below = d < cutoff
    return below if target - below.sum() <= above.sum() - target else above


def growth_intervals(x, log_ratios, queries):
    """LightGBM area multipliers in ascending quantile order. Calibration is external."""
    from lightgbm import LGBMRegressor

    predictions = []
    for q in (0.1, 0.5, 0.9):
        model = LGBMRegressor(
            objective="quantile",
            alpha=q,
            num_leaves=5,
            n_estimators=60,
            learning_rate=0.05,
            min_child_samples=12,
            n_jobs=1,
            random_state=42,
            verbosity=-1,
        )
        model.fit(np.asarray(x), log_ratios)
        predictions.append(model.booster_.predict(np.asarray(queries), num_threads=1))
    return np.exp(np.sort(predictions, axis=0).T)


def discovery_trial(train, test, labels):
    """Station-day classifier. Caller supplies strictly earlier training rows."""
    from lightgbm import LGBMClassifier

    model = LGBMClassifier(
        n_estimators=90,
        num_leaves=12,
        min_child_samples=80,
        learning_rate=0.05,
        random_state=42,
        n_jobs=1,
        verbosity=-1,
    )
    model.fit(train, labels)
    return model.booster_.predict(test, num_threads=1)


def local_extension(before, current, elapsed, horizon, *, cells=None):
    """Extrapolate local boundary displacement. Optional predicted area constrains expansion."""
    a, b = np.asarray(before, bool), np.asarray(current, bool)
    if a.ndim != 2 or a.shape != b.shape or not a.any() or not b.any() or min(elapsed, horizon) <= 0:
        raise ValueError("Two registered nonempty masks and positive intervals required")
    # Trace each outside cell back to the nearest current edge. Restrict the extrapolation
    # of the previous interval to limit the influence of a single map correction.
    distance, nearest = distance_transform_edt(~b, return_indices=True)
    delta = distance_transform_edt(~a)[tuple(nearest)] * min(2, horizon / elapsed)
    if cells is None:
        return distance <= delta
    if not np.isfinite(cells) or cells < 0:
        raise ValueError("Invalid predicted area")
    target = min(b.size, max(int(b.sum()), round(cells)))
    if target == b.sum():
        return b.copy()
    cost = distance / (1 + delta)
    threshold = np.partition(cost.ravel(), target - 1)[target - 1]
    low, high = cost < threshold, cost <= threshold
    return low if target - low.sum() <= high.sum() - target else high


def fractional_growth(current, cells, *, before=None, elapsed=None, horizon=None):
    """Allocate a nonshrinking footprint in cell equivalents, sharing the last distance tie.

    Supply an earlier footprint and both intervals to favor the moving edge.
    Output describes area fractions, not ignition probabilities.
    """
    mask = np.asarray(current, dtype=bool)
    if mask.ndim != 2 or not mask.any() or not np.isfinite(cells) or cells < 0:
        raise ValueError("Expected a nonempty footprint and finite nonnegative area")
    if before is None:
        if elapsed is not None or horizon is not None:
            raise ValueError("Directional allocation needs a previous footprint")
        cost = distance_transform_edt(~mask)
    else:
        previous = np.asarray(before, dtype=bool)
        if (
            previous.shape != mask.shape
            or not previous.any()
            or any(t is None or not np.isfinite(t) or t <= 0 for t in (elapsed, horizon))
        ):
            raise ValueError("Expected registered masks and positive finite intervals")
        distance, nearest = distance_transform_edt(~mask, return_indices=True)
        displacement = distance_transform_edt(~previous)[tuple(nearest)]
        cost = distance / (1 + displacement * min(2, horizon / elapsed))
    target = np.clip(cells, mask.sum(), mask.size)
    cutoff = np.partition(cost.ravel(), int(np.ceil(target)) - 1)[int(np.ceil(target)) - 1]
    result = (cost < cutoff).astype(float)
    tied = cost == cutoff
    result[tied] = (target - result.sum()) / tied.sum()
    return result


def growth_step(previous, current, cell):
    """One hour of net scenario growth and outward support change on eight bearings.

    Report the largest projection of the new envelope beyond the previous one.
    This can include spotting. A bearing is omitted on ties or absent growth.
    """
    before, after = np.asarray(previous, bool), np.asarray(current, bool)
    if (
        before.ndim != 2
        or before.shape != after.shape
        or not before.any()
        or (before & ~after).any()
        or not np.isfinite(cell)
        or cell <= 0
    ):
        raise ValueError("Need nested masks and a positive cell size")

    def support(mask):
        y, x = np.nonzero(mask)
        return np.array(
            [
                -y.min(),
                (x - y).max() / np.sqrt(2),
                x.max(),
                (x + y).max() / np.sqrt(2),
                y.max(),
                (y - x).max() / np.sqrt(2),
                -x.min(),
                -(x + y).min() / np.sqrt(2),
            ]
        )

    shift = (support(after) - support(before)) * cell
    best = np.flatnonzero(np.isclose(shift, shift.max(), rtol=1e-10, atol=1e-9))
    added = int(np.count_nonzero(after & ~before))
    return dict(
        new_cells=added,
        growth_ha_h=added * cell**2 / 1e4,
        max_advance_m=float(shift.max()),
        advance_bearing_deg=45 * int(best[0]) if len(best) == 1 else None,
    )
