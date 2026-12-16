"""Probability updates for one optional observation per scenario.

The same dimensionless calculation applies to any mutually exclusive reading
categories. Model-implied gains require independent validation.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np


@dataclass(frozen=True)
class ReadingValue:
    prior: np.ndarray
    gain: np.ndarray


def reading_value(probabilities, conditional) -> ReadingValue:
    """Expected event probability and Brier loss reduction, by candidate.

    The last axis indexes possible readings, including an inconclusive reading
    if applicable. Other dimensions can represent independent locations and times.
    Values have no implicit units of time or relative importance.
    """
    p, q = np.asarray(probabilities, dtype=float), np.asarray(conditional, dtype=float)
    if (
        not p.ndim
        or not p.size
        or p.shape != q.shape
        or not all(np.isfinite(a).all() and a.min() >= 0 and a.max() <= 1 for a in (p, q))
        or not np.allclose(p.sum(axis=-1), 1, atol=1e-10, rtol=0)
    ):
        raise ValueError("Expected matching probabilities and normalized reading weights")
    prior = (p * q).sum(axis=-1)
    return ReadingValue(prior, (p * (q - prior[..., None]) ** 2).sum(axis=-1))


def ensemble_readings(event, likelihood, weights=None):
    """Marginalize a binary outcome across weighted scenarios.

    Each row is a scenario. Columns of likelihood describe the mutually exclusive
    distributions of possible readings at a single candidate. Return marginal
    reading weights and outcome probabilities conditioned on each reading.
    """
    y = np.asarray(event, dtype=float)
    p = np.asarray(likelihood, dtype=float)
    w = np.ones(y.size) if weights is None else np.asarray(weights, dtype=float)
    if (
        y.ndim != 1
        or p.ndim != 2
        or p.shape[0] != len(y)
        or not p.size
        or w.shape != y.shape
        or not np.isin(y, [0, 1]).all()
        or not np.isfinite(w).all()
        or w.min() < 0
        or not np.isfinite(w.sum())
        or w.sum() <= 0
        or not np.isfinite(p).all()
        or p.min() < 0
        or p.max() > 1
        or not np.allclose(p.sum(axis=1), 1, atol=1e-10, rtol=0)
    ):
        raise ValueError("Invalid scenario distribution")
    w = w / w.sum()
    marginal = w @ p
    # An impossible reading cannot affect expected gain. Keep the prior there.
    conditional = np.divide((w * y) @ p, marginal, out=np.full(p.shape[1], w @ y), where=marginal > 0)
    return np.clip(marginal, 0, 1), np.clip(conditional, 0, 1)


def eligible_observation(
    *, acquired: datetime, published: datetime, cutoff: datetime, expires: datetime | None = None
) -> bool:
    """Use the half-open availability interval of a specific version in UTC."""
    stamps = [acquired, published, cutoff]
    if expires is not None:
        stamps.append(expires)
    if any(not isinstance(t, datetime) or t.utcoffset() is None for t in stamps):
        raise ValueError("Offset-aware timestamps required")
    start, posted, issue = [s.astimezone(timezone.utc) for s in stamps[:3]]
    return start <= posted <= issue and (expires is None or issue < expires.astimezone(timezone.utc))


@dataclass(frozen=True)
class ObservationVersion:
    """One unique version in an operator-supplied stream for a single incident."""

    key: int
    observed: datetime
    available: datetime
    expires: datetime | None = None


def latest_version(
    records: Iterable[ObservationVersion],
    cutoff: datetime,
    *,
    max_age: timedelta,
    processing: timedelta = timedelta(),
) -> ObservationVersion | None:
    """Return the newest eligible observation, breaking ties by entry time and key.

    A version must be published early enough for processing and still valid at
    cutoff. Unknown publication times cannot establish eligibility. Never use
    an age allowance as a substitute for a version timestamp.
    """
    if cutoff.utcoffset() is None or not timedelta() <= processing <= max_age:
        raise ValueError("Need an aware cutoff and a processing allowance within maximum age")
    cutoff = cutoff.astimezone(timezone.utc)
    seen = set()
    selected = None
    best = None
    for row in records:
        if type(row.key) is not int or row.key in seen:
            raise ValueError("Each version must have a unique integer key")
        seen.add(row.key)
        if not eligible_observation(acquired=row.observed, published=row.available, expires=row.expires, cutoff=cutoff):
            continue
        time = row.observed.astimezone(timezone.utc)
        entry = row.available.astimezone(timezone.utc)
        if cutoff - time > max_age or cutoff - entry < processing:
            continue
        order = (time, entry, row.key)
        if best is None or order > best:
            selected, best = row, order
    return selected
