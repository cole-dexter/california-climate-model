# Fire simulation performance in v2.7

Observatory 2.7 uses Python for weather, fuel calculations, validation, GeoJSON and the API. The optional Rust extension accelerates analytical terrain, single-source spread and Monte Carlo propagation. Both Rust spread calls release Python’s interpreter lock. Rayon splits work across ensemble members. Each server process has its own thread pool.

## Timed results

Each entry is the median of nine warm calls on a Linux x86-64 host with four CPUs of quota, Python 3.12.14 and release build ca-climate-core 0.2.0 with four Rayon threads. These are local solver timings, including analytical terrain, grid expansion and contour construction. External data waits, HTTP, JSON encoding and browser rendering are outside the test.

| Workload | Returned grid | Python fallback | Rust enabled | Speedup |
|---|---:|---:|---:|---:|
| Camp 2018 replay, 11 hours | 129 × 129 | 230.36 ms | 14.61 ms | 15.77× |
| Woolsey 2018 replay, 11 hours | 201 × 201 | 419.47 ms | 25.34 ms | 16.55× |
| Monte Carlo, 48 members, six hours | 121 × 121 | 271.80 ms | 12.23 ms | 22.23× |
| Two simultaneous starts, six hours | 129 × 129 | 137.08 ms | 63.49 ms | 2.16× |

All fields matched across modes and repetitions after excluding the engine name and elapsed time. The last case uses Python propagation in both modes. Native elevation lookup accounts for the main difference there. These measurements compare the two installation choices on this machine. They do not measure forecast accuracy.

## What changed in this release

The grid solver now skips intermediate ellipse polygons and reuses the spread table when expanding the grid around an unchanged site. This removes 288 unused polygons per 48-member ensemble. The same optimization skips discarded hourly geometry in the historical growth calculation. The standard ellipse endpoint and output polygons remain available.

The native-enabled Monte Carlo median was 22.89 ms before these changes and 12.23 ms afterward. Camp dropped from 19.66 to 14.61 ms and Woolsey from 34.97 to 25.34 ms. These before and after runs used the same native library. The full historical report remained byte-identical.

## Reproduce

From the source checkout with a Rust toolchain and Python environment installed, run the following commands.

```sh
python -m pip install -r requirements.txt
python -m pip install ./rust_core
OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=4 python -m scripts.benchmark_spread --repeats 9 > performance.json
```

The [benchmark](../scripts/benchmark_spread.py) warms both paths once, alternates their execution order and disables the optional geography extension during the Python-only run. The two unobserved scenarios use 34.235° N, 118.701° W, 33 °C, 12% relative humidity and a 14 m/s wind from 45°. The ensemble uses seed 42. The replays use the application's reconstructed weather. [Grid limits](grid-accuracy.md) apply to every run.

For a running service, inspect `physics_kernel` at `/api/v1/status` and the `engine` in each spread response. The strongest candidate for further native work is a shared arrival queue for multiple starts. Test barrier handling, duplicates, spotting and grid expansion against Python before enabling it. Benchmark live imagery retrieval and rendering separately when investigating dashboard latency.
