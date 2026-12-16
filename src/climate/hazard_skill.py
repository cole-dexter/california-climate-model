"""Experimental weather bias correction. This module never changes operational forecasts."""

import csv
import gzip
import json
import zlib
from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import median

from ..utils.config import config
from .hazard_validation import HOUR, INDICATORS, OBSERVED, SOURCE, _read_panel, _scores, _utc

WARMUP = 6
RAIN_BINS = (0.25, 1, 3, 6, 12.7)
KEYS = ("wind", "rain")


def _fit(groups, history):
    """Median residual by station (wind) or predicted intensity (precipitation)."""
    samples = defaultdict(list)
    for cycle in history:
        for (site, _), ((raw, obs, _), _, _) in groups[cycle].items():
            samples["wind", site].append(obs["wind"] - raw["wind"])
            samples["rain", bisect_right(RAIN_BINS, raw["rain"])].append(obs["rain"] - raw["rain"])
    # Shrink corrections in sparse groups toward zero (unchanged HRRR).
    return {key: median(errors) * len(errors) / (len(errors) + 40) for key, errors in samples.items()}


def _summary(rows):
    output = []
    for key in KEYS:
        label, unit, threshold = INDICATORS[key]
        raw, previous, adjusted = (_scores(rows[key], threshold, index) for index in (0, 2, 3))
        output.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "threshold": threshold,
                "n": raw["n"],
                "raw": raw,
                "persistence": previous,
                "candidate": adjusted,
                "hit_changes": {
                    label: {
                        "gained": sum(1 for r in rows[key] if r[1] >= threshold and r[i] < threshold <= r[3]),
                        "lost": sum(1 for r in rows[key] if r[1] >= threshold and r[3] < threshold <= r[i]),
                    }
                    for label, i in (("raw", 0), ("persistence", 2))
                },
                "mae_change": round(adjusted["mae"] - raw["mae"], 4),
            }
        )
    return output


def _walk_forward(groups):
    pooled = defaultdict(list)
    folds = []
    cycles = sorted(groups, key=_utc)
    for cycle in cycles:
        # Reserve 1h for report timing and 24h for observation arrival after the last valid hour.
        history = [c for c in cycles if _utc(c) + 49 * HOUR <= _utc(cycle)]
        if len(history) < WARMUP:
            continue
        offsets = _fit(groups, history)
        rows = defaultdict(list)
        for (site, _), ((raw, observed, previous), _, _) in groups[cycle].items():
            for key in KEYS:
                bucket = site if key == "wind" else bisect_right(RAIN_BINS, raw["rain"])
                adjusted = max(0.0, raw[key] + offsets.get((key, bucket), 0.0))
                row = raw[key], observed[key], previous[key], adjusted
                rows[key].append(row)
                pooled[key].append(row)
        folds.append(
            {
                "cycle": cycle,
                "training_cycles": len(history),
                "last_training_cycle": history[-1],
                "training_hours": sum(len(groups[c]) for c in history),
                "indicators": _summary(rows),
            }
        )
    if not folds:
        raise ValueError("No eligible evaluation windows")
    return {
        "status": "available",
        "source": SOURCE,
        "observation_source": OBSERVED,
        "lead_hours": [5, 24],
        "matched_hours": len(pooled["wind"]),
        "training_cycles": folds[0]["training_cycles"],
        "test_cycles": len(folds),
        "first_test_cycle": folds[0]["cycle"],
        "last_test_cycle": folds[-1]["cycle"],
        "method": "Expanding history of earlier cycles only, separated by at least 49 h. Median error correction by airport for wind and by forecast intensity for rain, shrunk toward zero.",
        "baseline": "Previous day at the same station and UTC hour. All methods use identical matched hours.",
        "limitations": [
            "Exploratory retrospective comparison on selected episodes. No change to live forecasts.",
            "Sparse extremes, correlated hours and airport siting limit generalization. Lower average error can conceal missed extremes.",
            "Airport data may include later archive corrections. The gap allows for reporting delay, not an as-issued guarantee.",
        ],
        "indicators": _summary(pooled),
        "folds": folds,
    }


@lru_cache(maxsize=2)
def _study(folder, metadata_time, data_time):
    manifest = json.loads((folder / "forecast_events.json").read_text())
    data = gzip.decompress((folder / "forecast_pairs.csv.gz").read_bytes())
    return _walk_forward(_read_panel(manifest, data))


def forecast_skill() -> dict:
    """Read the integrity-checked, paired HRRR and airport archive offline."""
    folder = Path(config.data_dir) / "hazards"
    try:
        return _study(
            folder,
            (folder / "forecast_events.json").stat().st_mtime_ns,
            (folder / "forecast_pairs.csv.gz").stat().st_mtime_ns,
        )
    except (OSError, EOFError, zlib.error, csv.Error, KeyError, TypeError, ValueError, IndexError, OverflowError):
        return {
            "status": "unavailable",
            "matched_hours": 0,
            "training_cycles": 0,
            "test_cycles": 0,
            "indicators": [],
            "folds": [],
            "limitations": ["Missing or invalid verification archive."],
        }


def correct_ensemble(training, forecasts, *, retain_exceedances=False):
    """Blend earlier-cycle residual learners with a raw, lead-matched forecast.

    Rows are [wind, rain, temperature, previous wind, previous rain, UTC hour, lead].
    Training tuples contain a row and the corresponding [wind, rain] observations.
    """
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    import numpy as np

    x, y = map(np.asarray, zip(*training))
    query = np.asarray(forecasts)
    if (
        x.ndim != 2
        or x.shape[1] != 7
        or y.shape != (len(x), 2)
        or query.ndim != 2
        or query.shape[1] != 7
        or not all(np.isfinite(a).all() for a in (x, y, query))
    ):
        raise ValueError("Invalid forecast panel")
    predictions = []
    with threadpool_limits(1):
        for i in range(2):
            offsets = []
            for loss in ("absolute_error", "squared_error"):
                model = HistGradientBoostingRegressor(
                    loss=loss, max_iter=40, max_leaf_nodes=8, min_samples_leaf=40, early_stopping=False, random_state=42
                )
                model.fit(x, y[:, i] - x[:, i])
                offsets.append(model.predict(query))
            predictions.append(np.maximum(0.0, query[:, i] + np.mean(offsets, axis=0)))
    corrected = np.stack(predictions, axis=1)
    if retain_exceedances:
        # Keep known raw threshold crossings while allowing additional ones.
        bounds = np.array([INDICATORS[k][2] for k in ("wind", "rain")])
        protected = (query[:, :2] >= bounds) & (corrected < bounds)
        corrected[protected] = query[:, :2][protected]
    return corrected
