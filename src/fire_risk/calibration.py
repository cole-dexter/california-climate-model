"""Delayed, partially pooled calibration for the station-day discovery experiment."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from statistics import fmean
from typing import Iterable

import numpy as np

from ..utils.config import config
from . import occurrence

METHOD = "station-region-v1"
REPORTING_DELAY = 7
# Target D is issued on D-1. Outcome T can be checked on T+8, after seven full days.
LAG = REPORTING_DELAY + 2
WINDOW = 90
DAY = timedelta(days=1)


def history_window(target: date) -> tuple[date, date]:
    last = target - LAG * DAY
    return max(target.replace(month=1, day=1), last - (WINDOW - 1) * DAY), last


def _region(site):
    latitude = site["latitude"]
    return "North" if latitude >= 38 else "Central" if latitude >= 35 else "South"


def _limit(value):
    return max(-math.log(2), min(math.log(2), value))


@dataclass(frozen=True)
class Observation:
    day: date
    station: str
    original: float
    seasonal: float
    outcome: bool


@dataclass(frozen=True)
class Scored(Observation):
    experimental: float


@dataclass
class _Residuals:
    n: int = 0
    error: float = 0.0
    information: float = 0.0

    def add(self, probability: float, outcome: bool):
        self.n += 1
        self.error += outcome - probability
        self.information += probability * (1 - probability)


class Correction:
    """One shrunken intercept update. All stations on a date use the same frozen history."""

    def __init__(self, target: date, history: Iterable[Observation], sites: dict):
        first, self.cutoff = history_window(target)
        self.regions = {station: _region(site) for station, site in sites.items()}
        self.local = defaultdict(_Residuals)
        self.regional = defaultdict(_Residuals)
        for record in history:
            if first <= record.day <= self.cutoff and record.station in self.regions:
                self.local[record.station].add(record.original, record.outcome)
                self.regional[self.regions[record.station]].add(record.original, record.outcome)

    def estimate(self, station: str, probability: float) -> dict:
        local = self.local[station]
        total = self.regional[self.regions[station]]
        # Use peers only for the prior, then shrink the local update toward that prior.
        peer = _limit((total.error - local.error) / (12 + total.information - local.information))
        offset = _limit((local.error + 8 * peer) / (8 + local.information))
        odds_factor = math.exp(offset)
        adjusted = probability * odds_factor / (1 + probability * (odds_factor - 1))
        return {
            "method": METHOD,
            "probability": adjusted,
            "cutoff": self.cutoff.isoformat(),
            "station_n": local.n,
            "peer_n": total.n - local.n,
        }


def replay(records: list[Observation], sites: dict) -> list[Scored]:
    """Replay in Pacific-date order. Outcomes enter the history after verification lag."""
    by_date = defaultdict(list)
    for record in records:
        by_date[record.day].append(record)
    scored = []
    history = []
    for target, batch in sorted(by_date.items()):
        correction = Correction(target, history, sites)
        for row in batch:
            p = correction.estimate(row.station, row.original)["probability"]
            scored.append(Scored(**vars(row), experimental=p))
        history.extend(batch)
    return scored


def _metrics(rows, *, include_reliability=False):
    if not rows:
        return {}
    observed = fmean(r.outcome for r in rows)
    result = {}
    for key in ("original", "experimental", "seasonal"):
        p = [getattr(r, key) for r in rows]
        mean = fmean(p)
        result[key] = {
            "brier": fmean((v - r.outcome) ** 2 for v, r in zip(p, rows)),
            "mean_probability": mean,
            "bias": mean - observed,
        }
        if include_reliability:
            # Ten fixed probability bins match the original archive evaluation.
            bins = defaultdict(list)
            for value, row in zip(p, rows):
                bins[min(int(value * 10), 9)].append((value, row.outcome))
            curve = []
            for index, pairs in sorted(bins.items()):
                predictions, outcomes = zip(*pairs)
                curve.append(
                    {
                        "lower": index / 10,
                        "upper": (index + 1) / 10,
                        "n": len(pairs),
                        "predicted": fmean(predictions),
                        "observed": fmean(outcomes),
                    }
                )
            result[key]["reliability"] = curve
            result[key]["ece"] = sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in curve) / len(rows)
    return result


def _comparisons(rows):
    """Resample whole seven-day blocks, keeping sites and forecasts paired."""
    start = min(r.day for r in rows)
    weeks = defaultdict(list)
    for row in rows:
        weeks[(row.day - start).days // 7].append(row)
    groups = list(weeks.values())
    sizes = np.array(list(map(len, groups)))
    n = len(groups)
    weights = np.random.default_rng(31).multinomial(n, np.full(n, 1 / n), size=2000)
    result = {}
    for key in ("original", "seasonal"):
        sums = np.array(
            [
                sum((r.experimental - r.outcome) ** 2 - (getattr(r, key) - r.outcome) ** 2 for r in week)
                for week in groups
            ]
        )
        lo, hi = np.quantile((weights @ sums) / (weights @ sizes), [0.025, 0.975])
        result[key] = {
            "difference": float(sums.sum() / len(rows)),
            "lower": float(lo) if n > 1 else None,
            "upper": float(hi) if n > 1 else None,
            "weeks": n,
        }
    return result


def _summary(rows, expected, *, include_reliability=False):
    return {
        "n": len(rows),
        "event_days": sum(r.outcome for r in rows),
        "observed_rate": fmean(r.outcome for r in rows) if rows else None,
        "expected_days": expected,
        "coverage": len(rows) / expected if expected else None,
        "metrics": _metrics(rows, include_reliability=include_reliability),
    }


def _alerts(rows, expected, previous):
    """Descriptive station-month flags. Neither alerts nor thresholds feed the forecast."""
    flags = []
    coverage = len(rows) / expected
    if coverage < 0.8:
        flags.append("low_coverage")
    if previous is not None and previous - coverage >= 0.15:
        flags.append("coverage_drop")
    residuals = _Residuals()
    for row in rows:
        residuals.add(row.seasonal, row.outcome)
    if residuals.n >= 20 and abs(residuals.error) >= max(0.10 * residuals.n, 2 * math.sqrt(residuals.information)):
        flags.append("high_rate" if residuals.error > 0 else "low_rate")
    return flags


def evaluate(rows: list[Scored], sites: dict, start: date, end: date, *, prospective: bool) -> dict:
    """Compare only common station-days, with explicit coverage and a research gate."""
    monthly = defaultdict(list)
    by_station = defaultdict(list)
    by_site_month = defaultdict(list)
    days = defaultdict(int)
    for offset in range((end - start).days + 1):
        day = start + offset * DAY
        if day.month != 12:
            days[day.isoformat()[:7]] += 1
    for row in rows:
        month = row.day.isoformat()[:7]
        monthly[month].append(row)
        by_station[row.station].append(row)
        by_site_month[row.station, month].append(row)
    alerts, stations = [], []
    improved = eligible = 0
    for station, site in sorted(sites.items()):
        previous = None
        flags, series = [], []
        for month, n in days.items():
            group = by_site_month[station, month]
            issues = _alerts(group, n, previous)
            previous = len(group) / n
            entry = {"month": month, "flags": issues, **_summary(group, n)}
            series.append(entry)
            if issues:
                flags.extend(issues)
                alerts.append({"station_id": station, "month": month, "flags": issues})
        stats = _summary(by_station[station], sum(days.values()))
        if stats["n"] >= 30:
            eligible += 1
            improved += stats["metrics"]["experimental"]["brier"] < stats["metrics"]["original"]["brier"]
        stations.append({**site, "region": _region(site), "flags": sorted(set(flags)), "series": series, **stats})
    months = [{"month": m, **_summary(monthly[m], n * len(sites))} for m, n in days.items()]
    summary = _summary(rows, sum(days.values()) * len(sites), include_reliability=True)
    comparisons = _comparisons(rows)
    scores = summary["metrics"]
    checks = {
        "sample": len({r.day for r in rows}) >= 90 and eligible >= 10,
        "coverage": summary["coverage"] >= 0.80,
        "majority": improved * 2 > eligible,
        "bias": abs(scores["experimental"]["bias"]) <= min(0.03, abs(scores["original"]["bias"])),
        "beats_original": (comparisons["original"]["upper"] or 0) < 0,
        "beats_seasonal": (comparisons["seasonal"]["upper"] or 0) < 0,
    }
    status = ("review" if prospective else "replay_pass") if all(checks.values()) else "hold"
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "method": METHOD,
        "lag_days": LAG,
        "window_days": WINDOW,
        "prospective": prospective,
        **summary,
        "comparisons": comparisons,
        "gate": {"status": status, "checks": checks, "improved": improved, "eligible": eligible},
        "stations": stations,
        "months": months,
        "alerts": alerts,
    }


@lru_cache(maxsize=1)
def calibration_report() -> dict:
    """Retrospective walk-forward experiment on the frozen discovery archive."""
    model, summary, histories, sites = occurrence._load(config.data_dir / "occurrence")
    records = []
    for station, history in sorted(histories.items()):
        for day, row in history.items():
            target = date.fromisoformat(day)
            prediction = occurrence.predict_occurrence(
                station,
                target,
                date.fromisoformat(row["weather_day"]),
                model=model,
                **{k: float(row[k]) for k in occurrence.UNITS},
            )
            records.append(
                Observation(
                    target,
                    station,
                    prediction["probability"],
                    prediction["baseline_probability"],
                    int(row["reports"]) > 0,
                )
            )
    start, end = (date.fromisoformat(summary[key]) for key in ("holdout_start", "holdout_end"))
    return evaluate(replay(records, sites), sites, start, end, prospective=False)
