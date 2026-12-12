# Historical backtest performance

The historical report still evaluates the same [fire cases, timing checks and baselines](benchmark.md). Its canonical JSON matched the complete report from local revision `dfd032dc7ce81fb61d3c4abeb401f01990ed1bf2`, including the weather metadata, calibrated intervals and original v2.4 comparison.

## What runs in parallel

The archive supplies 32 profile runs, 30 observation runs and six forecast runs. The Rust extension accepts all 68 independent simulations in one call. It releases Python's interpreter lock and uses Rayon across runs. Inside each run, the solver integrates the hours sequentially and rounds intermediate distances just as the Python model does. Ordered collection keeps each prediction attached to its source case.

The grid solver shares the native hourly rate calculation. It supplies its own fuel moisture and uses its existing flat-terrain table settings. Fuel model constants come from Python. A Python installation without the new extension still evaluates the original hourly spread equations.

Both paths score the 62 risk assessments using a single feature matrix per report. This reduces repeated calls to the fitted scikit-learn estimators. No estimator is fitted on the report cases. This batching accounts for much of the gain over v2.7.

## Warm timings

| Complete historical report | Median wall time | Speed relative to v2.7 |
|---|---:|---:|
| v2.7 | 343.86 ms | 1.00× |
| v2.8 with Python hourly spread | 86.25 ms | 3.99× |
| v2.8 with Rust hourly spread | 45.13 ms | 7.62× |

This local run used Linux x86-64, a four-CPU quota, Python 3.12.14, one BLAS thread and four Rayon threads. The Rust module was compiled in release mode. Each path ran once to warm up and nine more times with alternating execution order on a shared host. Timing starts with the loaded risk engine, includes archive lookup, weather preparation, spread, inference, calibration and report construction, and excludes per-case logging, JSON encoding and HTTP. It measures a warm service workload. Starting the CLI also loads dependencies and trains the synthetic ensemble.

## Check parity and measure locally

Install the current extension in a development environment and run the parity tests.

```sh
python -m pip install ./rust_core
python -m pytest -q tests/test_parallel_backtest.py
```

The following command compares the two current spread solvers. Running the same snippet in a checkout of the v2.7 revision above measures the previous implementation. Use the same environment for comparisons. Both current paths may use native geography if the extension is installed.

```sh
OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=4 python - <<'PY'
from hashlib import sha256
from inspect import signature
import json
from statistics import median
from time import perf_counter
from src.fire_risk import backtest as b

engine = b.FireRiskEngine()
engine.logger.log_fire_risk_assessment = lambda *args, **kwargs: None
modes = {"2.7": {}}
if "use_rust" in signature(b.run_california_wildfire_backtest).parameters:
    assert b._history_spread is not None, "Build the current extension first"
    modes = {"Python spread": {"use_rust": False}, "Rust spread": {"use_rust": True}}

timings = {name: [] for name in modes}
for i in range(10):
    for name in list(modes)[::1 if i % 2 else -1]:
        start = perf_counter()
        result = b.run_california_wildfire_backtest(engine, **modes[name])
        elapsed = (perf_counter() - start) * 1000
        if i:
            timings[name].append(elapsed)
        payload = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        assert sha256(payload.encode()).hexdigest() == "91d571593867d6520c88326b02406b73ac65aee8ae21c1adf2ff26faab3d8806"

for name, times in timings.items():
    print(name, round(median(times), 2), "ms")
PY
```

The digest covers the bundled archive. After an intentional change to data or scientific methods, review the changed fields and update the reference together with the source revision. A new timing alone does not justify changing the digest.
