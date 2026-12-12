# Upgrading to Observatory 2.7

This release combines the 2.5–2.7 roadmap into version 2.7.0. The SQLite and PostgreSQL schemas are unchanged. Existing monitors continue to use the previous alert logic. Keep your existing database and configuration when upgrading.

## Install

The Python wheel includes the built dashboard and the frozen datasets. In a writable directory with a fresh Python 3.12 virtual environment, install the wheel and start a local server.

```sh
python -m pip install ./california_climate_model-2.7.0-py3-none-any.whl
API_HOST=127.0.0.1 API_WORKERS=1 climate-api
```

For a source installation, run these commands from the checkout with Python 3.12 and Node 22. The update adds h5py for NOAA observations. Build the UI before starting the API. Docker users can rebuild with `docker compose up -d --build`.

```sh
python -m pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

The optional Rust engine is still **ca-climate-core 0.2.0**. The Docker build installs it automatically. For a source installation with a Rust toolchain, run `python -m pip install ./rust_core` and restart the service. Check [engine status](http://localhost:8000/api/v1/status) and see the [timing comparison](performance-2.7.md).

Open [Backtest](http://localhost:8000/dashboard/?view=backtest), [Hazards](http://localhost:8000/dashboard/?view=hazards) or the [API reference](http://localhost:8000/docs). The interactive map requires WebGL 2. Live services require network access.

## Changes by milestone

### 2.5 · Wildfire validation

- [Growth](benchmark.md) uses corrected ellipse geometry, archived weather for 30 fires, two separate controls and a frozen v2.4 comparison. Only 11 cases have documented start times. The other 19 use calendar windows. Keep the prior-year correction and intervals in the report only. A simple prior median outperformed the correction.
- [New reports](occurrence.md) compares days with and without a recorded discovery. [Final size](severity.md) estimates whether an eligible fire reaches at least 100 acres by the end of the incident. Both show test statistics and uncertainty. Treat them as experimental. Neither determines alerts.
- [2D spread and Monte Carlo](grid-accuracy.md) now expand when fire reaches the grid edge. Inspect `grid_status` for clipping after expansion. Set `auto_expand=false` for fixed-grid comparisons. The 2D model accepts additional simultaneous starts and circular fuel breaks.

### 2.6 · Environmental evidence

- [Historical weather](historical-weather.md) includes 606 station hours and 108 paired forecast hours from six NOAA HRRR cases. The benchmark uses the archived snapshots, so rerunning the report requires no live feeds.
- [Nearby observations](environment.md) includes RAWS, field fuel moisture, FIRMS, GOES fire and lightning, burn scars, treatments, streamflow and snow water. Check age, coverage, elevation and watershed before using a measurement. The panel shows supporting evidence, with optional inputs for selected calculations. Stale samples stay out of live results.

### 2.7 · Hourly hazards

The [eight indicators](hazards.md) cover flash flooding, atmospheric rivers, post-fire debris flows, heat, overnight heat, dry lightning, smoke and compound stress. Inspect missing inputs and assumptions at each hour. NWS thunder periods supply a labeled proxy. Smoke transport and runoff are simplified scenarios. The indicators have no regional event calibration. Follow official warnings for safety decisions.

## Reproduce validation

Run `california-climate backtest --output validation.json` after installing the wheel, or `python -m src.cli backtest --output validation.json` in the source tree. CI also exports this report. It contains the newly computed growth comparisons plus archived discovery and final-size evaluations. The individual methods pages link to training scripts and data refresh instructions. If using a custom `DATA_DIR`, include the new nested data directories before starting the API.

Use `growth.fire_summary` for the 30 fires. The original `growth.summary` includes both controls for compatibility. Review source and timing flags for every row. All station-driven acreage estimates undershot the stored targets. The older [2.4 migration guide](upgrade-2.4.md) covers monitor settings, database drivers and GeoJSON compatibility.
