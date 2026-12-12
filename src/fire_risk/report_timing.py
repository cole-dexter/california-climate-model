"""Offline CAL FIRE report-time replay. No calibration against the reported sizes."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from ..climate.models import AtmosphericConditions, GeographicPoint
from ..data_ingestion.historical_weather import HOUR, PACIFIC, _utc, benchmark_weather
from ..utils.config import config
from .backtest import _CONTAINMENT_DRAG, _area_scores
from .fire_indices import calculate_fuel_moisture_suite, calculate_rothermel_spread


def _targets(data, extra):
    with (data / "benchmark_timing.csv").open(encoding="utf-8", newline="") as stream:
        for record in csv.DictReader(stream):
            for side in ("prior", "next"):
                yield dict(
                    id=record["id"],
                    incident_start=record["cal_fire_start"],
                    incident_url=record["incident_url"],
                    reported_at=record[side + "_time"],
                    reported_acres=int(record[side + "_acres"]),
                    report_url=record[side + "_url"],
                    report_group=side,
                )
    for key, item in extra.items():
        for report in item["additional_reports"]:
            yield dict(
                id=key,
                incident_start=item["incident_start"],
                incident_url=item["incident_url"],
                report_group="supplemental",
                **report,
            )


def _condition(row):
    bounds = dict(
        temperature=(-80, 65), humidity=(0, 100), wind_speed=(0, 125), wind_direction=(0, 360), precipitation=(0, 500)
    )
    if not all(lo <= row[k] <= hi for k, (lo, hi) in bounds.items()):
        raise ValueError("Invalid supplementary weather")
    return AtmosphericConditions(
        **{k: row[k] for k in bounds}, pressure=1013.25, cloud_cover=0, visibility=18, uv_index=0
    )


def _forcing(case, report, extra, mode):
    """Return timestamped interval starts. A station value applies only after its observation."""
    start, stop = _utc(report["incident_start"]), _utc(report["reported_at"])
    if start.astimezone(PACIFIC).date().isoformat() != case["date"]:
        raise ValueError("Agency start date differs from benchmark date")
    if (
        stop <= start
        or report["reported_acres"] <= 0
        or not report["report_url"].startswith(report["incident_url"] + "/updates/")
    ):
        raise ValueError("Invalid update timestamp, acreage or source")
    # Read through the clock hour containing the report, then clip at the exact minute.
    horizon = math.ceil((stop - start.replace(minute=0, second=0, microsecond=0)) / HOUR)
    weather, meta = benchmark_weather(case, mode, hours=min(horizon, case["run_hours"]))
    if not weather:
        raise ValueError(meta["reason"])
    if (
        meta["timing"] != "documented"
        or _utc(meta["start_time"]) != start
        or meta["timing_url"] != report["incident_url"]
    ):
        raise ValueError("Archive start or incident does not match CAL FIRE")
    valid = list(map(_utc, meta["valid_times"]))
    station = mode == "observed"
    if station:
        prefix = extra.get("initial", {})
        if prefix.get("station") != meta["station"]:
            raise ValueError("No matching pre-start station reading")
        prior = prefix["sample"]
        samples = [(_utc(prior["observed"]), _condition(prior)), *zip(map(_utc, meta["observation_times"]), weather)]
        flags = set(meta["quality_flags"] + prior["flags"])
    else:
        samples = [(v - HOUR, w) for v, w in zip(valid, weather)]
        cycle = _utc(meta["cycle_time"])
        issue = max(_utc(meta["published"][str((v - cycle) // HOUR)]) for v in valid)
    end = valid[-1]
    extension = extra.get(mode, {})
    extended = stop > end
    for row in extension.get("rows", []):
        if end >= stop:
            break
        end += HOUR
        if _utc(row["valid"]) != end:
            raise ValueError("Missing or misaligned extended weather hour")
        if station:
            stamp = _utc(row["observed"])
            if extension["station"] != meta["station"] or abs(stamp - end) > HOUR / 3:
                raise ValueError("Station or timestamp changed in weather extension")
            flags.update(row["flags"])
        else:
            stamp = end - HOUR
            published = _utc(extension["published"][str((end - cycle) // HOUR)])
            if (
                extension["url"] != meta["url"]
                or _utc(extension["cycle_time"]) != cycle
                or not cycle <= published <= start
            ):
                raise ValueError("Extended forecast unavailable at start or cycle changed")
            issue = max(issue, published)
        samples.append((stamp, _condition(row)))
    if stop > end:
        raise ValueError("Update after final archived weather hour")
    samples = [(t, w) for t, w in samples if t < stop]
    if (
        not samples
        or samples[0][0] > start
        or any(not a < b <= a + HOUR for (a, _), b in zip(samples, [t for t, _ in samples[1:]] + [stop]))
    ):
        raise ValueError("Weather gap or missing initial sample")
    if station:
        report.update(
            station_id=meta["station"],
            station_distance_km=meta["distance_km"],
            station_flags=sorted(flags),
            station_url=meta["url"],
            station_initial_url=prefix["url"],
            station_extension_url=extension["url"] if extended else None,
            station_first_observed=samples[0][0].isoformat(),
            station_last_observed=samples[-1][0].isoformat(),
        )
    else:
        report.update(
            hrrr_issue_time=issue.isoformat(),
            hrrr_cycle_time=cycle.isoformat(),
            hrrr_url=meta["url"],
            hrrr_upstream=meta["upstream"],
            hrrr_distance_km=meta["distance_km"],
        )
    return samples


def _area(case, start, stop, samples):
    """Accumulate the solver's hourly distances across clipped, piecewise-constant intervals."""
    point = GeographicPoint(case["latitude"], case["longitude"], case["elevation_m"])
    days, month = int(case["days_since_rain"]), int(case["month"])
    head = back = flank = 0.0
    for (stamp, w), until in zip(samples, [t for t, _ in samples[1:]] + [stop]):
        cursor = max(start, stamp)
        if until <= cursor:
            continue
        fm = calculate_fuel_moisture_suite(w.temperature, w.humidity, days, month, w.precipitation)
        step = calculate_rothermel_spread(
            ignition_point=point,
            conditions=w,
            vegetation_type=case["vegetation_type"],
            fuel_moisture_pct=fm["fm_1hr_pct"],
            slope_deg=case["slope_deg"],
            time_hours=1,
            live_fuel_moisture_pct=fm["fm_live_woody_pct"],
            days_since_rain=days,
            month=month,
            dead_fuel_multiplier=case.get("dead_fuel_multiplier", 1.0),
            include_perimeter=False,
        )
        while cursor < until:
            index = (cursor - start) // HOUR
            edge = min(until, start + (index + 1) * HOUR)
            # A fixed drag schedule gives every update the same trajectory prefix.
            weight = (edge - cursor) / HOUR * max(0.35, 1 - _CONTAINMENT_DRAG * index / case["run_hours"])
            head += step["spread_distance_m"] * weight
            back += step["backing_distance_m"] * weight
            flank += step["flank_distance_m"] * weight
            cursor = edge
    burnable = max(0.25, min(1.0, 1 - case.get("wui_barrier_fraction", 0.0)))
    return round(math.pi * 0.5 * (head + back) * flank * burnable / 4046.8564, 1)


def _score(rows, field):
    selected = [r for r in rows if r[field] is not None]
    stats = _area_scores(
        [dict(observed_acres=r["reported_acres"], predicted_acres=max(1.0, r[field])) for r in selected]
    )
    return dict(
        n=len(selected),
        incidents=len({r["id"] for r in selected}),
        median_factor_error=stats.get("median_factor_error"),
        within_2x_pct=stats.get("factor_of_2_accuracy_pct"),
        mean_absolute_error_acres=stats.get("mean_absolute_error_acres"),
        geometric_ratio=stats.get("geometric_ratio"),
    )


def report_timing_study() -> dict:
    """Replay all retained reports, preserving unscorable rows for coverage review."""
    data = Path(config.data_dir)
    cases = {c["id"]: c for c in json.loads((data / "california_wildfire_benchmarks.json").read_text())["benchmarks"]}
    archive = json.loads((data / "report_timing.json").read_text())
    extra = archive["cases"]
    reports = sorted(_targets(data, extra), key=lambda r: _utc(r["reported_at"]))
    first_seen = {}
    for row in reports:
        if row["report_group"] != "supplemental":
            row["page_sha256"] = archive.get("bracket_sha256", {}).get(row["report_url"])
        case = cases[row["id"]]
        start, stop = _utc(row["incident_start"]), _utc(row["reported_at"])
        elapsed = (stop - start) / HOUR
        first = first_seen.setdefault((row["id"], row["reported_acres"]), stop)
        row.update(
            name=case["name"],
            archive_acres=case["observed_acres"],
            archive_hours=case["run_hours"],
            elapsed_hours=round(elapsed, 4),
            hours_since_same_size_report=round((stop - first) / HOUR, 4) if first != stop else None,
            horizon_offset_hours=round(elapsed - case["run_hours"], 4),
            station_id=None,
            hrrr_issue_time=None,
        )
        for label, mode in (("station", "observed"), ("hrrr", "forecast")):
            row[label + "_acres"] = row[label + "_exclusion"] = None
            try:
                forcing = _forcing(case, row, extra.get(row["id"], {}), mode)
            except (ValueError, KeyError, TypeError, OverflowError) as error:
                row[label + "_exclusion"] = str(error)
            else:
                row[label + "_acres"] = _area(case, start, stop, forcing)
    scored = [r for r in reports if r["station_acres"] is not None or r["hrrr_acres"] is not None]
    pairs = [r for r in scored if r["station_acres"] is not None and r["hrrr_acres"] is not None]
    latest = {r["id"]: r for r in pairs}
    groups = {
        "": reports,
        "paired_": pairs,
        "latest_": latest.values(),
        "first_size_": [r for r in pairs if r["hours_since_same_size_report"] is None],
        "bracket_": [r for r in pairs if r["report_group"] != "supplemental"],
    }
    return dict(
        summary=dict(
            incident_count=len({r["id"] for r in reports}),
            report_count=len(reports),
            scored_count=len(scored),
            paired_count=len(pairs),
            excluded_count=len(reports) - len(scored),
            paired_incident_count=len(latest),
        ),
        metrics={
            prefix + label: _score(rows, label + "_acres")
            for prefix, rows in groups.items()
            for label in ("station", "hrrr")
        },
        reports=reports,
        provenance=dict(
            supplement_retrieved_utc=archive["retrieved_utc"],
            agency="CAL FIRE",
            no_indexed_updates=archive["no_indexed_updates"],
        ),
        limitations=[
            "Agency update times can lag mapping. Repeated sizes may be stale. Actual measurement times are unknown.",
            "Reports from one incident are correlated. Latest scores use one paired update per incident.",
            "Station replay uses observations up to each update. Only HRRR weather was issued by incident start.",
            "Fuels and site parameters are retrospective. This small selected sample cannot establish operational skill.",
            "Signed horizon offsets compare publication time with the archive horizon. Archive acreage is never a target here.",
        ],
    )
