"""Check optional ellipse and wind-path kernels on seeded synthetic grids."""

import argparse
import json
import platform
from statistics import median
from time import perf_counter

import numpy as np

from src.fire_risk import ellipse, embers


def benchmark(n=65, flights=32, repeats=5):
    if not 3 <= n <= 201 or not 1 <= flights <= 4096 or not 1 <= repeats <= 30:
        raise ValueError("Invalid size or repeats")
    rng = np.random.default_rng(2026)
    i, j = np.indices((n, n))
    phi = np.hypot(i - n // 2, j - n // 2) - 0.5
    theta = np.arctan2(i - n // 2, j - n // 2) / 3
    x, y = np.cos(theta), np.sin(theta)
    rate = rng.uniform(0.0003, 0.002, (n, n))
    fields = (phi, 0.7 * rate * x, 0.7 * rate * y, rate * x, rate * y, -0.6 * rate * y, 0.6 * rate * x, 900)
    particles = rng.uniform([0.25 * n, 0.25 * n, 0, -0.3, 500], [0.75 * n, 0.75 * n, 480, 0.3, 8000], (flights, 5))
    air = (x * 12, y * 12, 120, particles)
    result = dict(side=n, flights=flights, repeats=repeats, python=platform.python_version(), numpy=np.__version__)
    for name, op, inputs, has_native in [
        ("ellipse", ellipse.advance, fields, ellipse.advance_ellipse),
        ("embers", embers.trace, air, embers.trace_embers),
    ]:
        ref = np.asarray(op(*inputs, native=False))
        record = {}
        for label, use in [("python", False), ("rust", True)]:
            if use and not has_native:
                record[label] = None
                continue
            timings = []
            max_error = 0.0
            for _ in range(1 + repeats):
                start = perf_counter()
                output = op(*inputs, native=use)
                timings.append((perf_counter() - start) * 1000)
                np.testing.assert_allclose(ref, output, rtol=1e-10, atol=1e-9)
                max_error = max(max_error, float(np.max(abs(ref - np.asarray(output)))))
            record[label] = dict(median_ms=median(timings[1:]), samples_ms=timings[1:], max_abs_error=max_error)
        result[name] = record
    return result


def scenario(repeats=5):
    """Time one complete five-member, six-hour solver call on a synthetic terrain tile."""
    from src.climate.models import GeographicPoint
    from src.data_ingestion.landscape import LandscapeGrid
    from src.fire_risk import front

    if not 1 <= repeats <= 30:
        raise ValueError("Invalid repeats")
    side = 65
    i, j = np.indices((side, side))
    slope = 450 + 100 * np.sin(i / 10.0) + 35 * np.cos(j / 6.0)
    vegetation = np.where(i < 20, "grassland", "chaparral").astype(object)
    tile = LandscapeGrid(slope, vegetation, {})
    point = GeographicPoint(38.0, -120.0)
    forcing = [
        dict(east=7 + np.sin(i / 6.0), north=2 * np.cos(j / 9.0) - h, temperature=32, humidity=15) for h in range(6)
    ]
    report = dict(
        members=5,
        side=side,
        hours=len(forcing),
        cell=120,
        seeds=list(range(42, 47)),
        repeats=repeats,
        python=platform.python_version(),
        numpy=np.__version__,
    )
    for mode, advanced in [("drift", False), ("ellipse_and_embers", True)]:

        def solve(use):
            results = [
                front.spread(
                    point,
                    tile,
                    120,
                    forcing,
                    spotting=True,
                    elliptical=advanced,
                    wind_following=advanced,
                    seed=seed,
                    native=use,
                )
                for seed in report["seeds"]
            ]
            return np.stack([r[0] for r in results]), [r[1][-1]["spots"] for r in results]

        ref, spots = solve(False)
        summary = dict(total_spots=sum(spots), total_reached=int(np.isfinite(ref).sum()), rust=None)
        for name, use in [("python", False), ("rust", True)]:
            if use and (
                (advanced and not (ellipse.advance_ellipse and embers.trace_embers))
                or (not advanced and not front.advance_batch)
            ):
                continue
            samples = []
            error = 0.0
            for _ in range(1 + repeats):
                begin = perf_counter()
                x, counts = solve(use)
                samples.append(1000 * (perf_counter() - begin))
                np.testing.assert_allclose(x, ref, atol=1e-7, rtol=1e-10)
                inside = np.isfinite(ref)
                error = max(error, float(np.max(abs(x[inside] - ref[inside]))))
                if counts != spots:
                    raise AssertionError("Ember count mismatch")
            summary[name] = dict(median_ms=median(samples[1:]), samples_ms=samples[1:], max_error_seconds=error)
        report[mode] = summary
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--scenario", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            scenario(args.repeats)
            if args.scenario
            else [benchmark(n, k, args.repeats) for n, k in [(65, 32), (121, 32), (121, 256)]],
            indent=2,
            allow_nan=False,
        )
    )
