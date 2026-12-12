# Upgrading to Observatory 2.8.0

This release preserves the 2.7 observation archives, model coefficients and database schema. No migration or retraining is required. Python continues to serve the API, fetch data and run the machine learning models. The optional ca-climate-core 0.3.0 extension adds five ways to speed up calculations.

| Area | What to try |
|---|---|
| [Simultaneous ignitions](grid-accuracy.md) | Choose **2D terrain** and add up to 128 locations alongside the primary start. Inspect accepted starts, missing coverage, edge contact and treatment counts. A single spread queue prevents double-counting overlapping areas. |
| [Terrain and fuels](raster.md) | Enable mapped inputs to classify LANDFIRE fuels and fill gaps in elevation and fuel grids. Original coverage stays visible. |
| [Monte Carlo](performance.md) | Open **Model settings** to choose 5–1,024 members. The default remains 48. The engine combines burn counts in batches and displays the compute time and solver. |
| [Statewide hazards](statewide.md) | Choose Fosberg FFWI, surface HDW, heat exposure, wet bulb or wind chill from the map layer menu. The information button explains coverage and units. |
| [Historical growth](parallel-backtest.md) | Open **Backtest** or export the report. The historical runs execute in parallel and Python batches the risk assessments. |

## Install the packaged application

Extract the release and run these commands in its installer directory using a fresh virtual environment. The Python wheel includes the dashboard and historical data. Installing dependencies may require internet access.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install ./california_climate_model-2.8.0-py3-none-any.whl
```

On CPython 3.12 for Linux x86-64 with glibc 2.34 or later, enable the bundled native engine with this additional command.

```sh
python -m pip install ./optional/ca_climate_core-0.3.0-cp312-cp312-manylinux_2_34_x86_64.whl
```

On other platforms, unpack the source archive and run `python -m pip install ./rust_core` from the checkout with a Rust toolchain installed. You can also use the Python fallback. With the old 0.2 extension, single-start spread and ensembles retain native support and missing operations fall back to Python.

For a full source install, use the [README](../README.md#quick-start). Install dependencies with `python -m pip install -r requirements.txt` and build the dashboard with `(cd frontend && npm ci && npm run build)`. Docker builds the extension during image creation.

## Check the installation

```sh
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 3000
```

Open the [dashboard with 1,024 members](http://127.0.0.1:3000/dashboard/?mode=mc&members=1024). The [status endpoint](http://127.0.0.1:3000/api/v1/status) reports the active physics kernel. Look for version `0.3.0` when using the new extension. Set `RAYON_NUM_THREADS` before startup to cap each process. The [benchmarks](performance.md) used four threads. Live feeds and external basemap tiles require network access.

To compare the installed application with the supplied `validation.json`, run `california-climate backtest --output my-validation.json` from the activated environment. From a checkout use `python -m src.cli backtest --output my-validation.json`.

## Interpretation

The 2.8 historical report reproduced the 2.7 results. All 30 station-driven estimates fell below the archived area targets, with a median factor error of 9.96×. Only 11 fires have documented start times. See [benchmark limitations](benchmark.md) before interpreting acreage or treating any increase in ensemble size as evidence of forecast accuracy. Use official alerts for safety decisions.
