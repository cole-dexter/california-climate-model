# Observatory 2.8 performance

The most significant change for existing installations is simultaneous spread. The old extension generated elevations for a two-start fire but sent propagation to Python. The new Rust solver processes every ignition in the same time-ordered queue. Both grid models also use batched rates, precomputed directional speeds and compact terrain buffers.

## Comparing releases

These runs used the same Python 3.12.14 Linux x86-64 host, a four-CPU quota, four Rayon threads and one BLAS thread. Both releases had their respective native wheels enabled. Each median covers seven timed calls after one warm-up. All four results matched across versions after excluding engine and elapsed time.

| Offline calculation | 2.7 with core 0.2 | 2.8 with core 0.3 | Speedup |
|---|---:|---:|---:|
| Camp 2018, 11 hours | 13.80 ms | 10.10 ms | 1.37× |
| Woolsey 2018, 11 hours | 26.61 ms | 16.24 ms | 1.64× |
| 48-member ensemble, six hours | 12.89 ms | 5.60 ms | 2.30× |
| Two simultaneous starts, six hours | 65.14 ms | 5.86 ms | 11.12× |

The [historical growth report](parallel-backtest.md) also improved. A separate nine-run experiment measured 344 ms in 2.7 and 45 ms in 2.8 with the native engine. Much of that gain came from batching the 62 scikit-learn assessments. The weather and probability archives are unchanged.

## Comparing engines within 2.8

The same seven-pair experiment alternated which implementation ran first. All results agreed. For terrain, fuel IDs must match exactly and elevations may differ by up to 10⁻⁹ m. Other comparisons check all returned model fields after excluding timing and engine labels.

| Workload | Python fallback | Rust enabled | Speedup |
|---|---:|---:|---:|
| Camp 2018, 129 × 129 | 235.31 ms | 10.10 ms | 23.30× |
| Woolsey 2018, 201 × 201 | 425.20 ms | 16.24 ms | 26.18× |
| 48-member ensemble, 121 × 121 | 291.56 ms | 5.60 ms | 52.03× |
| Two starts, 129 × 129 | 134.63 ms | 5.86 ms | 22.97× |
| 1,024-member ensemble, 121 × 121 | 3,673.49 ms | 29.07 ms | 126.39× |
| [Partial terrain and fuel grid](raster.md), 201 × 201 | 116.74 ms | 2.20 ms | 53.19× |
| [Five statewide indicators](statewide.md), 1,068 sites | 6.59 ms | 2.14 ms | 3.08× |
| [Growth report](parallel-backtest.md), 68 simulations | 60.16 ms | 30.95 ms | 1.94× |

Results vary with hardware, load, weather and burned area. The native 1,024-member measurements ranged from 28.4 to 95.6 ms. A slower first request may include initialization. These results measure offline computation. Live data transfer, HTTP, JSON serialization and rendering add latency.

- Spread includes analytical terrain, any expansion, polygonization and result construction. Replays use their original reconstructed weather. The other spread cases use 34.235° N, 118.701° W, 33 °C, 12% RH, a 14 m/s wind from 45° and seed 42 where applicable.
- Terrain timing covers an in-memory tile with alternate rows of elevation and alternate columns of fuel missing. The Python measurement also disables native point geography. The separate [raster benchmark](raster.md) keeps point geography available.
- Statewide timing starts with a fixed weather frame. Weather generation dominates the full simulation request. The [statewide guide](statewide.md) includes full handler measurements.
- Growth timing reuses a fitted risk engine. Python handles the risk model in both modes. Each mode scores exactly the same ordered runs.

## Reproduce

From a checkout with a Rust toolchain and a Python virtual environment, run the following commands.

```sh
python -m pip install -r requirements.txt
python -m pip install ./rust_core
OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=4 python -m scripts.benchmark_spread --extended --repeats 7 > performance.json
```

Omit `--extended` to run only the four shared cases. To compare an installed v2.7 wheel and its matching extension, run that environment's Python with `-I scripts/benchmark_spread.py --repeats 7` from this checkout. Compare the per-case `output_sha256` values before comparing speed. See the [previous release measurements](performance-2.7.md) for background.

To limit concurrency, set `RAYON_NUM_THREADS` before launching the process and account for all API and worker processes on the machine. Each process owns its own pool. Larger ensembles narrow sampling noise conditional on the assumptions. They cannot fix biased input data or establish forecast skill.
