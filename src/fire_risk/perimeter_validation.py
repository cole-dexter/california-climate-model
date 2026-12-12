"""Retrospective grid checks against NIFC GeoMAC maps and NIST field evidence."""

from __future__ import annotations

import hashlib
import io
import json
import math
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_bounds, rowcol
from scipy.ndimage import binary_dilation, binary_erosion

from ..climate.models import GeographicPoint
from ..data_ingestion.historical_weather import HOUR, _utc
from ..data_ingestion.landscape import LandscapeGrid, _bounds, _classify_fuels
from ..utils.config import config
from .grid_spread import _mask_feature, _prepare_grid, simulate_2d_terrain_fire_spread, run_monte_carlo_fire_ensemble
from .report_timing import _condition

EVENTS = ("camp_fire_2018", "woolsey_fire_2018")
CELL, N, MEMBERS, SEED = 600, 121, 32, 42
RADIUS = N // 2
ACRES = CELL**2 / 4046.8564
BAND = np.ones((3, 3), dtype=bool)
NIST_SOURCE = "https://doi.org/10.18434/mds2-2954"


def _fraction(x, n):
    return round(float(x) / n, 5) if n else None


def _edge(mask):
    return bool(mask[[0, -1], :].any() or mask[:, [0, -1]].any())


def _map_band(reference):
    """Both sides of the mapped perimeter, including diagonal neighbors."""
    return binary_dilation(reference, BAND) & ~binary_erosion(reference, BAND)


def _score(model, probability, observed, valid):
    """Compare cell centers. A second pass excludes both sides of the one-cell mapping band."""
    predicted = probability >= 0.5
    intersection = int((predicted & observed & valid).sum())
    union = int(((predicted | observed) & valid).sum())
    positive = int((predicted & valid).sum())
    certain = valid & ~_map_band(observed)
    error = (probability.astype(float) - observed) ** 2
    return dict(
        model=model,
        predicted_acres=round(positive * ACRES, 1),
        intersection_cells=intersection,
        union_cells=union,
        iou=_fraction(intersection, union),
        precision=_fraction(intersection, positive),
        recall=_fraction(intersection, int((observed & valid).sum())),
        brier_score=round(float(error[valid].mean()), 7),
        mapped_brier_score=round(float(error[valid & observed].mean()), 7) if (valid & observed).any() else None,
        outside_brier_score=round(float(error[valid & ~observed].mean()), 7) if (valid & ~observed).any() else None,
        interior_brier_score=round(float(error[certain].mean()), 7) if certain.any() else None,
        interior_iou=_fraction(
            int((predicted & observed & certain).sum()), int(((predicted | observed) & certain).sum())
        ),
        boundary_reached=_edge(probability > 0),
    )


def _intervals(observed, valid):
    """Count each newly covered cell once, omitting map edges and cells later withdrawn."""
    cumulative = observed[0].copy()
    for i in range(1, len(observed)):
        persistent = np.logical_and.reduce(observed[i:])
        yield valid & binary_erosion(persistent, BAND) & ~binary_dilation(cumulative, BAND)
        cumulative |= observed[i]


def _arrival(model, predictions, intervals):
    early = matched = total = 0
    for previous, current, eligible in zip(predictions, predictions[1:], intervals):
        total += int(eligible.sum())
        early += int((eligible & previous).sum())
        matched += int((eligible & current & ~previous).sum())
    return dict(
        model=model,
        interval_cells=total,
        on_time_pct=_fraction(matched * 100, total),
        missed_pct=_fraction((total - early - matched) * 100, total),
        early_pct=_fraction(early * 100, total),
    )


def _baseline(seconds):
    """Assign the standard model's first arrivals in order of radial distance, preserving its growth curve."""
    y, x = np.indices(seconds.shape)
    distance = (y - seconds.shape[0] // 2) ** 2 + (x - seconds.shape[1] // 2) ** 2
    flat = np.empty(seconds.size)
    flat[np.argsort(distance.ravel(), kind="stable")] = np.sort(seconds.ravel())
    return flat.reshape(seconds.shape)


def _photos(items, start, transform, valid, arrivals, ensemble, features):
    """Earliest photo per cell, counted only as evidence of presence by the report time."""
    if not items:
        return None
    seen = set()
    counts = {m: 0 for m in (*arrivals, "ensemble")}
    for item in sorted(items, key=lambda r: r["observed_at"]):
        x, y = item["longitude"], item["latitude"]
        r, c = rowcol(transform, x, y)
        elapsed = (_utc(item["observed_at"]) - start).total_seconds()
        if not (0 <= r < N and 0 <= c < N and valid[r, c] and elapsed > 0) or (r, c) in seen:
            continue
        seen.add((r, c))
        times = {}
        for model, seconds in arrivals.items():
            counts[model] += int(seconds[r, c] <= elapsed)
            times[model] = round(float(seconds[r, c]) / 3600, 3) if np.isfinite(seconds[r, c]) else None
        probability = float(ensemble(elapsed / 3600)[r, c])
        counts["ensemble"] += int(probability >= 0.5)
        features.append(
            dict(
                type="Feature",
                geometry=dict(type="Point", coordinates=[x, y]),
                properties=dict(
                    model="nist",
                    elapsed_hours=round(elapsed / 3600, 4),
                    object_id=None,
                    arrival_hours=times,
                    ensemble_probability=probability,
                    source_url=NIST_SOURCE,
                    **item,
                ),
            )
        )
    return dict(
        cells=len(seen),
        source_url=NIST_SOURCE,
        source_rows=len(items),
        runs=[dict(model=m, by_report_pct=_fraction(n * 100, len(seen)), by_report_cells=n) for m, n in counts.items()],
    )


def _weather(event, start, duration):
    samples = event["weather"]
    if len(samples) != math.ceil(duration):
        raise ValueError("Incomplete station coverage")
    schedule = []
    for hr, sample in enumerate(samples):
        stamp = start + hr * HOUR
        if not stamp - HOUR < _utc(sample["observed"]) <= stamp:
            raise ValueError("Station reading after interval start or too old")
        cond = _condition(sample)
        schedule.append(
            dict(
                hour=hr,
                temperature=cond.temperature,
                humidity=cond.humidity,
                wind_speed=cond.wind_speed,
                wind_direction=cond.wind_direction,
                precipitation=cond.precipitation,
            )
        )
    return _condition(samples[0]), schedule


def _landscape(key, bands):
    dem = bands[key + "_DEM"]
    fuels = _classify_fuels(bands[key + "_FBFM40"])
    valid = fuels.astype(bool)
    if dem.shape != (N, N) or valid.shape != (N, N) or not np.isfinite(dem).all() or not valid[RADIUS, RADIUS]:
        raise ValueError("Invalid landscape")
    # Preserve offshore NoData as an excluded domain barrier, never a synthetic fuel.
    fuels[~valid] = "nonburnable"
    return LandscapeGrid(dem, fuels, {"status": "available" if valid.all() else "partial"}), valid


def _evaluate(key, event, maps, bands):
    start = _utc(event["start"])
    elapsed = [(_utc(feature["properties"]["observed_at"]) - start) / HOUR for feature in maps]
    if not elapsed or elapsed[0] <= 0 or any(b <= a for a, b in zip(elapsed, elapsed[1:])):
        raise ValueError("Invalid map chronology")
    point = GeographicPoint(event["latitude"], event["longitude"])
    transform = from_bounds(*_bounds(point.latitude, point.longitude, CELL, N), N, N)
    landscape, valid = _landscape(key, bands)
    initial, schedule = _weather(event, start, elapsed[-1])
    options = dict(
        ignition_point=point, cell_size_m=CELL, grid_radius_cells=RADIUS, landscape=landscape, auto_expand=False
    )
    common = dict(
        **options,
        conditions=initial,
        time_hours=elapsed[-1],
        wind_schedule=schedule,
        fuel_moisture_pct=6.0,
        enable_spotting=True,
        return_arrival_grid=True,
    )
    standard = simulate_2d_terrain_fire_spread(**common)
    terrain = simulate_2d_terrain_fire_spread(
        **common, dynamic_moisture=True, terrain_wind=True, physical_spotting=True
    )
    seconds = np.asarray(standard["arrival_seconds"])
    arrivals = {"baseline": _baseline(seconds), "grid": seconds, "terrain": np.asarray(terrain["arrival_seconds"])}
    predictions = {m: [] for m in (*arrivals, "ensemble")}

    def ensemble(hours):
        # Reuse the member seed across all exact map and photo times.
        distribution = run_monte_carlo_fire_ensemble(
            **options,
            base_conditions=initial,
            time_hours=hours,
            seed=SEED,
            n_members=MEMBERS,
            return_probability_grid=True,
        )
        return np.asarray(distribution["probability_grid"])

    grid = _prepare_grid(point, RADIUS, CELL, True, None)
    features, observations, observed = [], [], []
    for feature, hours in zip(maps, elapsed):
        props = feature["properties"]
        reference = rasterize([feature["geometry"]], out_shape=(N, N), transform=transform).astype(bool)
        if not (reference & valid).any():
            raise ValueError("Map outside validation domain")
        observed.append(reference)
        overlay = dict(observed_at=props["observed_at"], elapsed_hours=round(hours, 4), object_id=props["object_id"])
        features.append({**feature, "properties": dict(**overlay, model="observed", source_url=props["source_url"])})
        band = _mask_feature(_map_band(reference) & valid, grid, hours, "mapping_band")
        band["properties"].update(model="mapping_band", **overlay)
        features.append(band)
        probabilities = {m: times <= hours * 3600 for m, times in arrivals.items()}
        probabilities["ensemble"] = ensemble(hours)
        runs = []
        for model, values in probabilities.items():
            mask = values >= 0.5
            predictions[model].append(mask)
            runs.append(_score(model, values, reference, valid))
            outline = _mask_feature(mask & valid, grid, hours, model)
            outline["properties"].update(model=model, **overlay)
            features.append(outline)
        flags = []
        if props["method"] != "Infrared Image":
            flags.append("mixed_mapping_methods")
        if props["observed_at"][11:19] == "00:00:00":
            flags.append("possible_date_only")
        if not reference[RADIUS, RADIUS]:
            flags.append("ignition_cell_outside_map")
        if _edge(reference) or any(score["boundary_reached"] for score in runs):
            flags.append("possible_domain_clipping")
        observations.append(
            dict(
                **props,
                elapsed_hours=round(hours, 4),
                observed_cells=int((reference & valid).sum()),
                quality_flags=flags,
                contains_start_cell=bool(reference[RADIUS, RADIUS]),
                boundary_reached=_edge(reference),
                empty_brier_score=round(float(reference[valid].mean()), 7),
                runs=runs,
            )
        )
    # Restricted sensitivity removes mixed-method snapshots, clock placeholders
    # and apparent partial maps. No interpolation between unmatched map times.
    accepted = [i for i, row in enumerate(observations) if not row["quality_flags"]]
    infrared = []
    if len(accepted) >= 2:
        strict = list(_intervals([observed[i] for i in accepted], valid))
        infrared = [_arrival(model, [masks[i] for i in accepted], strict) for model, masks in predictions.items()]
    intervals = list(_intervals(observed, valid))
    arrival = [_arrival(m, p, intervals) for m, p in predictions.items()]
    nist = _photos(event.get("photos"), start, transform, valid, arrivals, ensemble, features)
    summary = {name: value for name, value in event.items() if name not in ("weather", "photos")}
    summary.update(
        event_id=key,
        observations=observations,
        arrival=arrival,
        infrared_arrival=infrared,
        infrared_object_ids=[observations[i]["object_id"] for i in accepted],
        nist=nist,
        scored_cells=int(valid.sum()),
        missing_fuel_cells=int((~valid).sum()),
        weather_flags=sorted({flag for sample in event["weather"] for flag in sample["flags"]}),
    )
    return summary, dict(type="FeatureCollection", features=features)


@lru_cache(maxsize=1)
def _study(folder: Path, revisions: tuple):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if (manifest["cell_size_m"], manifest["grid_dimension"]) != (CELL, N):
        raise ValueError("Grid registration mismatch")

    def read(filename):
        raw = (folder / filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["sha256"][filename]:
            raise ValueError("Progression archive digest mismatch")
        return raw

    events, overlays = [], {}
    with np.load(io.BytesIO(read("landscape.npz")), allow_pickle=False) as bands:
        for key in EVENTS:
            maps = json.loads(read(key + ".geojson"))["features"]
            event, overlay = _evaluate(key, manifest["events"][key], maps, bands)
            events.append(event)
            overlays[key] = overlay
    summary = dict(
        status="available",
        source="NIFC GeoMAC 2018",
        source_url=manifest["source"],
        metadata_url=manifest["metadata_url"],
        retrieved_utc=manifest["retrieved_utc"],
        cell_size_m=CELL,
        grid_dimension=N,
        ensemble_members=MEMBERS,
        seed=SEED,
        events=events,
        limitations=[
            "GeoMAC timestamps refer to map creation in local time. Field observations can be older and incomplete.",
            "Mixed Woolsey maps omit the ignition cell. The midnight Camp time may lack subdaily precision.",
            "Arrival intervals use newly mapped interior cells. NIST photos establish presence by a time only.",
            "The radial baseline preserves standard grid area. Monte Carlo uses fixed perturbed initial weather and a 50% contour.",
            "The Brier score includes unburned background. A small score alone does not demonstrate useful predictions.",
            "Two retrospective incidents, six dependent maps and distant stations cannot establish operational accuracy.",
        ],
    )
    return summary, overlays


def _results():
    folder = Path(config.data_dir) / "progression"
    names = ["manifest.json", "landscape.npz", *(key + ".geojson" for key in EVENTS)]
    return _study(folder, tuple((folder / name).stat().st_mtime_ns for name in names))


def perimeter_report() -> dict:
    """Offline scorecard with separate incident and observation rows."""
    return deepcopy(_results()[0])


def perimeter_geojson(event_id: str) -> dict:
    """Map polygons, model footprints and Camp Fire photo locations."""
    if event_id not in EVENTS:
        raise ValueError("Unknown progression event")
    return deepcopy(_results()[1][event_id])
