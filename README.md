# California Climate Model

Explore California weather, county climate history, hourly hazards and wildfire spread in one self-hosted workstation. Compare scenarios, replay historical events and export the underlying calculations through the dashboard or Python API. The Observatory is a research and teaching tool. For safety decisions, follow official alerts and instructions from local authorities.

[![CI](https://github.com/cole-dexter/california-climate-model/actions/workflows/ci.yml/badge.svg)](https://github.com/cole-dexter/california-climate-model/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Development preview** · [Explore local fire fronts, mapped weather and basin scenarios](docs/experimental-front.md). Try directional spread, moving embers, hourly growth markers and mixed rain and snow. You can also [record perimeter and fuel observations](docs/observation-inputs.md), [check satellite availability](docs/environment.md#time-and-confidence) or [benchmark native and CUDA kernels](docs/gpu.md). These options are experimental. The stable fire model and warning thresholds are unchanged.

### Local fire outlook for a home server

On this preview branch, run `docker compose -f docker-compose.home.yml up -d --build outlook` with Docker Compose 2.24+ and BuildKit. Open [Local fire outlook](http://127.0.0.1:8000/dashboard/?view=local). The service listens on loopback, stores SQLite data in a named volume and needs no Redis or GPU. Use `docker compose -f docker-compose.home.yml down` to stop it while keeping the volume. Keep the server private.

- **Outlook** shows experimental discovery estimates for 20 km squares and relative report concentration within each square. A forecast can cover fewer than 24 hours during a weather outage. Verify the time window and source age. [Inputs, limits and credits](data/local/README.md).
- **Nearby activity** separates agency points and unconfirmed heat signals. Missing data cannot establish safety. The point weather check and enabled monitor checks share coordinates with weather providers. An address lookup also sends the address to a geocoder. To avoid geocoding, enter coordinates in Monitors.
- **Optional monitoring** uses `docker compose -f docker-compose.home.yml --profile watch up -d --build`. It checks enabled monitors every five minutes after the previous pass. Stop both services with `docker compose -f docker-compose.home.yml --profile watch down`. Review [home.env.example](home.env.example) before enabling delivery. Keep secrets in an untracked `home.env`. Model estimates, hypothetical spread and satellite detections never trigger notifications.
- **Optional verification** uses `HOME_LEDGER=true` in `home.env` with the watch profile. The server saves a fixed forecast before 12 UTC and checks reports at least seven days after the forecast window closes. Read its results with `docker compose -f docker-compose.home.yml exec outlook python -m src.cli local-ledger report`. Only paired records are scored. Monitor addresses are excluded from the ledger.

Local prediction accuracy is unverified. Follow official emergency alerts and evacuation instructions.

## Observatory 3.5

[Get started](#quick-start) · [What changed and how to upgrade](docs/upgrade-3.5.md) · [Reproduce the validation](docs/upgrade-3.5.md#reproduce-the-results) · [Performance](docs/grid-physics.md#reproduce-offline)

**Evidence** puts model errors beside the observations. Step through six [time-stamped fire maps](docs/perimeter-validation.md), compare modeled and mapped growth at the same scale, and highlight cells where the boundary matters. The last Woolsey comparison improved from 29.2% to 37.1% overlap with experimental physics. The two earlier comparisons got worse, and the Camp Fire remained badly underestimated. The default solver is unchanged.

![Woolsey Fire at the third map update, with the mapped edge over the experimental two-dimensional footprint](docs/screenshots/dashboard_progression.png)

- Explore [discovery probability errors](docs/calibration.md) by station and month. The regional adjustment lowered Brier score by 6.5% but overpredicted report frequency by 3.79 percentage points.
- Check [wind and rain corrections](docs/hazard-evidence.md), [nearby weather stations and satellite detections](docs/field-observations.md), and source freshness. Corrections remain experimental.
- Rotate the [3D terrain view](docs/terrain.md), examine elevations, fuels and coverage, and follow the selected hour’s wind. The wind animation uses the selected point’s weather.
- Try [adaptive spacing, incremental updates, changing fuel moisture, local wind adjustments and ember travel](docs/grid-physics.md) under **Model settings → 2D**. Python supports all settings. The optional Rust 0.4.0 kernel accelerates spread calculations.

![Camp Fire replay terrain with surface elevation, atmospheric conditions and input coverage](docs/screenshots/dashboard_terrain.png)

### Workstation

Select a location on **Map**, then open **Workstation**. Choose a weather source, adjust the timeline and experiment with fuels, ignitions or terrain. Save a run, change one assumption and compare the two results. The workstation links the selected hour to the hazard outlook and the location to its county climate history.

![Workstation comparing October baseline weather with Diablo winds in Butte County](docs/screenshots/dashboard_workstation.png)

**Save run** keeps up to 12 named comparisons in the current browser. **Export study** downloads a JSON record with the selected time, weather series, settings, county data, hazard inputs and outputs, and modeled fire geometry where applicable. Use [Import study](docs/study-import.md) to read stored results offline or rerun the model using the stored weather. Reopening a saved run recalculates its inputs. Live data can change.

### Maps and hazards

Choose **Map layer** to explore [Fosberg FFWI, surface HDW, heat exposure, wet bulb or wind chill](docs/statewide.md). The information button explains each layer and reports site coverage. The spread inspector shows the engine, elapsed computation time, grid extent and any rejected ignitions.

![Fire weather across California and a local Monte Carlo ensemble](docs/screenshots/dashboard_statewide.png)

**Hazards** shows eight hourly indicators and [nearby environmental observations](docs/environment.md). Under **Forecast validation**, compare archived NOAA HRRR predictions with 8,686 matched station-hours across 22 windows at 20 airports. On these selected dates, heat exposure recall was 85.3%. Hourly heavy precipitation recall was only 12.5% (2 hits out of 16 observations). These checks measure weather thresholds. See the [methods and limitations](docs/hazard-validation.md) and [input guide](docs/hazards.md).

### Weather and replays

A single timeline updates the selected point, indices, wind and weather layers. The URL saves the mode, hour, location, units and model settings. Select a location on the map or use **Ctrl K** or **⌘ K** to find a station or replay.

| Mode | What you see |
| --- | --- |
| Simulation | Nine idealized scenarios on a common reference calendar. Compare two using the draggable divider. Set month, initial dry days and seed. The clock starts at 3 pm Pacific on the 15th. |
| Live CA | Open-Meteo hourly weather, fire indices, a seven-day outlook, air quality, CAL FIRE incidents and location-specific NWS warnings. Switch to snow depth, surface soil moisture, radar or drought. Radar and drought show the latest published layers and have independent timestamps. |
| Replay | Hourly reconstructions of the Camp Fire, Woolsey Fire, August Complex and January 2023 atmospheric river. For fires, compare early simulated spread with the final recorded CAL FIRE boundary. |

**Critical fire weather** means that a model threshold has been reached. Only the National Weather Service can issue an official Red Flag Warning. The live view reports missing feeds separately. See [weather inputs and timing](docs/observatory-weather.md), the [scenario comparison](docs/screenshots/dashboard_comparison.png) and the [phone layout](docs/screenshots/dashboard_mobile.png).

### Fire spread

Select **Model settings** to choose a Rothermel ellipse, a terrain grid with optional ember spotting or a Monte Carlo ensemble. Use **Fit fire** to examine the footprint. The 2D solver uses the available hourly sequence and holds the last sample if the run extends beyond the outlook. In Replay, the event clock also sets elapsed spread. Export modeled boundaries as GeoJSON using the download button or the settings dialog on a phone.

- [Grid expansion](docs/grid-accuracy.md) reruns clipped footprints at the same resolution. Check for residual edge contact. Additional ignitions and circular fuel breaks are available in 2D.
- Monte Carlo supports 5–1,024 members, with 48 by default. The map counts complete burned grids. Its lines enclose cells burned in at least 10%, 50% or 90% of runs. An empty region has no outline.
- The histogram summarizes **total area per run**. P10, median and P90 are area percentiles. They have a different meaning from the map lines.
- Optional [USGS 3DEP and LANDFIRE grids](docs/landscape.md) with [mapped raster processing](docs/raster.md) supply elevation and fuel classes, with coverage shown in the inspector. By default the analytical model runs locally. A mapped nonburnable ignition can produce zero surface spread, including at the default Malibu point. Structures and safety risks can still be present.

![2018 Camp Fire with a recorded final boundary and the four-hour modeled footprint](docs/screenshots/dashboard_camp_fire_replay.png)

### County climate history

Select one of 58 counties and a year from 1991 to 2025. Compare temperatures and precipitation against 1991–2020 normals and see trends per decade. High vapor pressure deficit days measure regional atmospheric drying. Nine counties share a nearby ERA5 reference with another county. The [source notes](docs/history.md) explain the sampling, calculations and limitations.

![Los Angeles County temperature anomalies and trends](docs/screenshots/dashboard_climate.png)

### Historical fire backtest

**Report timing** compares station and pre-start forecast weather at the [publication times of 27 CAL FIRE updates](docs/report-timing.md). Across 23 matched updates on six fires, median area error was 2.18× with station weather and 2.29× with HRRR. Four reports had conflicting dates. Publication can lag field mapping, and seven scored updates repeated an earlier size.

**Resolution** overlays [40 m and 120 m cells](docs/resolution-study.md) on the same 7.8 km square at Camp, Woolsey and the August Complex. Change the replay hour or terrain source and export either set of footprints. The charts flag grid clipping. Differences measure sensitivity to resolution.

![Hourly comparison of two modeled Camp Fire footprints](docs/screenshots/dashboard_resolution.png)

**Growth** compares 30 fires from 2003–2025 with two controls shown separately. Correcting the ellipse reduced median acreage error from 1.62× to 1.32× on the original reconstructed profiles. Substituting archived station observations gave **9.96×** median error. All 30 estimates fell below the stored targets. Only 11 starts have documented times. [Review the benchmark](docs/benchmark.md) and [weather archive](docs/historical-weather.md) before interpreting the scores.

**New reports** evaluates [daily discovery probabilities](docs/occurrence.md) for station catchments. Over 4,109 January–November 2026 station-days, ranking improved slightly over a station and month baseline (ROC AUC 0.804 vs 0.790). The predicted rate averaged 32.6% against 27.0% observed. Training excluded 2026, but its data were examined during development.

**Final size** estimates [the chance of reaching 100 acres](docs/severity.md) given a fire initially reported below 100 acres with positive recorded sizes. Of 1,949 eligible 2026 test fires, 21 reached the threshold. Predictions averaged 0.65% against 1.08% observed. Both probability models need prospective evaluation.

**Include discovery size** evaluates a separate experimental model using recorded incident size for fires marked out. It did not clearly outperform discovery acreage alone. [See the two cohorts](docs/severity.md).

**Prospective validation** tracks locally recorded, next-day discovery probabilities separately from the historical tests. See [how to record and verify station forecasts](docs/prospective.md).

Run `python -m src.cli backtest --output validation.json` for the full offline report. Use `--include-controls` to include both controls in the printed growth scores.

![Historical growth estimates, timing evidence and error comparison](docs/screenshots/dashboard_32fire_backtest.png)

## Quick start

### 1. Local API, dashboard and CLI

Use Python 3.12 and Node.js 22 for the same setup as the dashboard CI job. The standalone server uses SQLite. Build the frontend before starting the server so it can mount the assets.

```bash
git clone https://github.com/cole-dexter/california-climate-model.git
cd california-climate-model
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

Open the [Observatory](http://localhost:8000/dashboard), [API reference](http://localhost:8000/docs) or [Prometheus metrics](http://localhost:8000/metrics/). The map requires WebGL 2. External tiles and current feeds need network access. County history, scenario calculations, event reconstructions and bundled perimeters work locally.

**Upgrading an existing installation** requires reinstalling the Python dependencies and rebuilding the frontend. Version 3.5 reuses the 3.0 database schema. See the [upgrade notes](docs/upgrade-3.5.md) and [optional deployment settings](docs/deployment-3.5.md). If you have the optional Rust extension, install version 0.5.0.dev0 with the steps below to enable the new kernels. Before rebuilding Docker images, configure the two credentials described below.


### 2. Command-Line Interface

Run simulations directly from the terminal (no Redis/Docker required):

```bash
# Full atmospheric physics diagnostics for San Francisco
python -m src.cli diagnostics --lat 37.7749 --lon -122.4194 --scenario baseline

# Canadian FWI, Fosberg FFWI, and critical fire weather under a Santa Ana wind event in Malibu
python -m src.cli fire-risk --lat 34.1408 --lon -118.8062 --scenario santa_ana --month 10 --days-since-rain 35

# 6-hour Rothermel elliptical fire spread & Byram intensity in Paradise / Sierra Foothills
python -m src.cli spread --lat 39.8103 --lon -121.4358 --scenario diablo_wind --hours 6
```

### 3. Full Homelab Stack with Docker Compose

```bash
# New installation only. Do not replace an existing .env or database password.
if [ ! -e .env ]; then
    umask 077
    cp env.example .env
    printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
    printf 'GF_SECURITY_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
fi
docker compose config --quiet && docker compose up -d --build
```

Compose requires `POSTGRES_PASSWORD` and `GF_SECURITY_ADMIN_PASSWORD`. Existing installations must supply the credentials for the persisted services. Changing the file alone cannot rotate a password on an initialized volume. See [upgrading](docs/upgrade-3.0.md#upgrade).

Services started:
- **API & Observatory Dashboard**: `http://localhost:8000/dashboard`
- **Flower (Celery cluster monitor)**: `http://localhost:5555`
- **Prometheus**: `http://localhost:9090`
- **Grafana (pre-provisioned dashboard)**: `http://localhost:3000`

Pre-built multi-arch (`amd64` + `arm64`) container images are published automatically via GitHub Actions to:
```bash
docker pull ghcr.io/cole-dexter/california-climate-model:latest
```

### 4. Monitored Alert Addresses, Smart-Home & Notifications

Use **Monitors** in the dashboard or `/api/v1/monitors` to save a California location. Geocoding sends the entered address to OpenStreetMap Nominatim. The default wildfire search radius is 25 miles. NWS alerts, modeled fire danger and air quality use the selected point. The default modeled danger threshold is Very High and the US AQI trigger is 100. Older non-wildfire radius fields remain in the API for compatibility.

A provider outage leaves missing values unavailable. Confirmed alerts from other sources remain visible. Test notifications send real messages to configured channels. Set the environment variables in [env.example](env.example) for the services you want to use.

- **Home Assistant**: Native REST `notify.*` integration with **iOS/Android Critical Alerts** (bypasses Do Not Disturb on `extreme` severity) + `california_climate_alert` event bus. Ready-to-paste automation blueprint in [`integrations/home-assistant/california_climate_automations.yaml`](integrations/home-assistant/california_climate_automations.yaml).
- **Apple HomeKit (Homebridge Plugin)**: Zero-dependency plugin in [`integrations/homebridge-california-climate/`](integrations/homebridge-california-climate/README.md) exposing each monitored address in Apple Home as a native **Smoke Sensor**, **Air Quality Sensor (PM2.5)**, **Temperature/Humidity Sensor**, and **Red Flag Warning Sensor**.
- **ntfy, Discord & Slack**: Self-hosted or `ntfy.sh` push alerts, Discord rich embeds, and Slack Block Kit cards.
- **Apprise Universal Router**: Set `APPRISE_URLS` to route alerts to **80+ services** (Telegram, Pushover, Gotify, Email/SMTP, Matrix, Signal, etc.) in one line.

### 5. Optional Local Rust Kernel Build & Kubernetes / Proxmox k3s

Check the active engine at [API status](http://localhost:8000/api/v1/status). See [the Python and Rust comparison](docs/performance.md) to reproduce the timed runs.

- **Rust Compute Kernel (optional locally; auto-built in Docker)**:
  ```bash
  pip install maturin
  maturin build --release --manifest-path rust_core/Cargo.toml -i python3
  pip install --force-reinstall rust_core/target/wheels/ca_climate_core-0.5.0.dev0-*.whl
  ```
- **Standard Kubernetes** requires [cluster secrets](k8s/README.md) before running `bash k8s/deploy.sh`.
- **Proxmox k3s**: See [`proxmox/INSTALLATION_GUIDE.md`](proxmox/INSTALLATION_GUIDE.md) and [`proxmox/README.md`](proxmox/README.md).

---

## API Reference

### Monitored Alert Addresses (`/api/v1/monitors`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/monitors/defaults` | Recommended incident-specific default alert ranges & rationale |
| `GET` | `/api/v1/monitors` | List all saved monitored addresses & radius preferences |
| `POST` | `/api/v1/monitors` | Add a monitored address (auto-geocodes via zero-key OSM Nominatim) |
| `PATCH` | `/api/v1/monitors/{id}` | Update wildfire radius, minimum modeled danger, AQI threshold or enabled state |
| `DELETE` | `/api/v1/monitors/{id}` | Remove a monitored address |
| `POST` | `/api/v1/monitors/{id}/evaluate` | Evaluate active threats for one address (`?send_notifications=true`) |
| `POST` | `/api/v1/monitors/evaluate-all` | Sweep all enabled addresses (ideal for Home Assistant / Homebridge / cron) |

### Live Zero-Key Feeds & Homelab Alerting (`/api/v1/live`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/live/point-weather/{lat}/{lon}` | Open-Meteo current hour, 24-hour timeline and seven-day outlook |
| `GET` | `/api/v1/live/air-quality/{lat}/{lon}` | Live Open-Meteo US AQI, PM2.5, PM10, dust & smoke aerosols |
| `GET` | `/api/v1/live/calfire-incidents` | Live active California wildfires from CAL FIRE Public GeoJSON |
| `GET` | `/api/v1/live/observations` | Live NOAA/NWS METAR observations (`?persist=true` updates DB & daily FWI) |
| `GET` | `/api/v1/live/alerts` | NWS alerts statewide or at a point with latitude and longitude query parameters |
| `GET` | `/api/v1/live/wildfires` | Live active California wildfires from NIFC WFIGS |
| `GET` | `/api/v1/live/elevation/{lat}/{lon}` | Live USGS 3DEP terrain elevation (with analytical DEM fallback) |
| `GET` | `/api/v1/live/alerts/channels` | List all configured notification channels (HA, ntfy, Discord, Slack, Apprise) |
| `POST` | `/api/v1/live/alerts/test` | Send a test notification to all configured channels |
| `GET` | `/api/v1/live/alerts/history` | Retrieve persisted homelab alert audit log |

### Validation and sensitivity

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/terrain/{latitude}/{longitude}?year=2025` | Elevation, fuels and coverage for the 3D terrain scene |
| `GET` | `/api/v1/field-observations?latitude=34.14&longitude=-118.80` | RAWS, SNOTEL and VIIRS near the selected point |
| `GET` | `/api/v1/hazard-evidence/sources?latitude=34.14&longitude=-118.80` | Weather, gauge, watershed, smoke and burn evidence |
| `GET` | `/api/v1/hazard-evidence/forecast-skill` | Paired wind and precipitation corrections |
| `GET` | `/api/v1/validation/calibration` | Regional discovery adjustment, uncertainty and reporting checks |
| `GET` | `/api/v1/validation/perimeters` | Paired overlap, cell probabilities and arrival comparisons |
| `GET` | `/api/v1/validation/perimeters/{event_id}` | Matched GeoJSON footprints and mapping sensitivity band |
| `GET` | `/api/v1/validation/candidate-checks` | Review criteria and per-incident scores |
| `GET` | `/api/v1/validation/report-timing` | Published CAL FIRE updates and paired growth scores |
| `GET` | `/api/v1/validation/resolution` | Fixed-domain replay areas and footprint overlap |
| `GET` | `/api/v1/validation/resolution/{event_id}?terrain=mapped&cell_size_m=40` | Hourly GeoJSON at 40 m or 120 m |
| `GET` | `/api/v1/validation/hazards` | Six weather thresholds, error scores and previous-day comparisons |
| `GET` | `/api/v1/validation/station-skill` | Historical Brier scores by station |
| `GET` | `/api/v1/validation/prospective` | Aggregate scores of locally issued forecasts |
| `GET` | `/api/v1/severity/summary?with_size=true` | Separate discovery-size experiment and annual tests |

### Climate history and landscape inputs

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/history/counties` | County normals, annual values and decadal trends. Filter by FIPS with `?fips=06037` |
| `GET` | `/api/v1/landscape/summary/{lat}/{lon}` | Elevation and fuel coverage for a spread grid |
| `GET` | `/api/v1/landscape/perimeter/{event_id}` | Final CAL FIRE perimeter and containment date |

### Climate, Replays & Distributed Tiling (`/api/v1/climate`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/climate/timeline/{lat}/{lon}` | Hourly point weather and indices for one scenario, or add `?live=true` for Open-Meteo |
| `GET` | `/api/v1/climate/current/{lat}/{lon}` | Full atmospheric physics diagnostics (VPD, wet-bulb, $\theta$, $\theta_e$, LCL, solar GHI, FAO-56 $ET_0$, DEM slope/aspect) |
| `GET` | `/api/v1/climate/forecast/{lat}/{lon}` | Temporally coherent hourly forecast (`?hours=24&scenario=santa_ana`) |
| `GET` | `/api/v1/climate/compare-scenarios/{lat}/{lon}` | Side-by-side Baseline vs. Santa Ana vs. Heat Dome vs. CMIP6 SSP2-4.5/SSP5-8.5 |
| `GET` | `/api/v1/climate/elevation-profile/{lat}/{lon}` | Downwind 12 km California analytical elevation profile |
| `GET` | `/api/v1/climate/replays/{event_id}` | Replay `camp_fire_2018`, `woolsey_fire_2018`, `august_complex_2020`, or `atmospheric_river_2023` |
| `GET` | `/api/v1/climate/statewide-snapshot` | California weather and five statewide hazard layers |
| `POST` | `/api/v1/climate/simulate-tiled` | Parallel Celery chord tile fan-out across multi-node homelab workers |

### Wildfire Risk, 16-Dir 2D Spread, Monte Carlo & Backtest (`/api/v1/fire-risk`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/fire-risk/fwi/{lat}/{lon}` | Scenario-aware Canadian FWI, Fosberg FFWI, HDW, modeled critical fire weather and risk score |
| `GET` | `/api/v1/fire-risk/fwi-history/{station_id}` | Persisted day-over-day stateful Canadian FWI history from PostgreSQL/SQLite |
| `POST` | `/api/v1/fire-risk/spread-immediate` | Dead+Live Rothermel + Van Wagner Crown Fire + Albini Spotting & GeoJSON perimeter |
| `POST` | `/api/v1/fire-risk/spread-2d` | Rust-accelerated 16-dir 2D terrain Dijkstra spread, ember spotting & hourly isochrones |
| `POST` | `/api/v1/fire-risk/monte-carlo` | 5–1,024 member Monte Carlo burn-probability contours (10%, 50%, 90% GeoJSON) |
| `GET` | `/api/v1/fire-risk/backtest` | Growth for 30 historical fires, two controls, weather comparisons and prior-year baselines |
| `GET` | `/api/v1/occurrence/summary` and `/api/v1/occurrence/outlook` | Discovery backtest and archived station-days |
| `POST` | `/api/v1/occurrence/predict` | Discovery estimate from supplied lagged inputs |
| `GET` | `/api/v1/severity/summary` and `/api/v1/severity/outlook` | Final-size study and estimate by discovery location, month and hour |
| `GET` | `/api/v1/environment/nearby` | Timestamped environmental evidence, archived by default, current with `live=true` |
| `POST` | `/api/v1/hazards/outlook` | Hourly indicators with availability and assumptions |
| `GET` | `/api/v1/hazards/weather` and `/api/v1/hazards/thunder` | Optional forecast inputs and NWS thunder periods |
| `GET` | `/api/v1/fire-risk/model-info` | ML ensemble metrics on synthetic data ($R^2$, RMSE) & feature list |

---

## Project Structure

```text
california-climate-model/
├── src/
│   ├── api/                    # FastAPI app, middleware & routes (climate, fire_risk, live, monitors, tasks)
│   ├── climate/                # Atmospheric physics, analytical CA DEM, 8 zones, AR(1) & CMIP6 engine, replays
│   ├── fire_risk/              # Canadian FWI, Dead+Live Rothermel, Van Wagner Crown Fire, 2D spread, probability models and validation
│   ├── data_ingestion/         # Zero-key Open-Meteo, CAL FIRE, NOAA/NWS, NIFC WFIGS & USGS 3DEP feeds
│   ├── db/                     # SQLAlchemy 2.0 ORM (PostgreSQL / SQLite) for FWI state, alerts & monitored addresses
│   ├── workers/                # Distributed Celery workers & chord tile fan-out
│   ├── utils/                  # Multi-channel alerting (HA, ntfy, Discord, Slack, Apprise), geocoder & Prometheus
│   └── cli.py                  # Standalone Click CLI
├── rust_core/                  # Rust terrain, spread, ensemble, statewide and historical kernels
├── frontend/                   # React + TypeScript + Tailwind + shadcn/ui + MapLibre GL JS + Apache ECharts Observatory
├── integrations/
│   ├── homebridge-california-climate/  # Apple HomeKit / Homebridge dynamic platform plugin
│   └── home-assistant/                 # Home Assistant Critical Alert & automation YAML blueprint
├── data/                       # NOAA normals, county climate history, landscape samples and fire benchmarks
├── tests/                      # Unit, scientific consistency, Rust parity & API integration tests
├── docker/                     # Entrypoint, Prometheus & auto-provisioned Grafana dashboards
├── k8s/ & proxmox/             # Kubernetes manifests & Proxmox k3s deployment guides
└── .github/workflows/          # CI tests + native amd64/arm64 multi-arch GHCR Docker publishing
```

---

## Testing & Quality

```bash
pip install -r requirements-dev.txt

# Run the full test suite with coverage
pytest tests/ -v --cov=src --cov-report=term-missing

# Run linter
ruff check src/ tests/ scripts/

# Run integration checks after building the dashboard
node --test integrations/homebridge-california-climate/index.test.js
(cd frontend && npx playwright install chromium && npm run test:e2e)
```

---

## Scientific References

- **Van Wagner, C.E. (1987).** *Development and Structure of the Canadian Forest Fire Weather Index System.* Canadian Forestry Service, Forestry Technical Report 35.
- **Rothermel, R.C. (1972).** *A Mathematical Model for Predicting Fire Spread in Wildland Fuels.* USDA Forest Service Research Paper INT-115.
- **Anderson, H.E. (1983).** *Predicting Wind-Driven Wild Land Fire Size and Shape.* USDA Forest Service Research Paper INT-305.
- **Scott, J.H. & Burgan, R.E. (2005).** *Standard Fire Behavior Fuel Models: A Comprehensive Set for Use with Rothermel's Surface Fire Spread Model.* USDA Forest Service RMRS-GTR-153.
- **Fosberg, M.A. (1978).** *Weather in Wildland Fire Management: The Fire Weather Index.* Proceedings of the Conference on Sierra Nevada Meteorology.
- **Srock, A.F. et al. (2018).** *The Hot-Dry-Windy Index: A New Fire Weather Index.* Atmosphere, 9(7), 279.
- **Bolton, D. (1980).** *The Computation of Equivalent Potential Temperature.* Monthly Weather Review, 108(7), 1046–1053.
- **Allen, R.G. et al. (1998).** *Crop Evapotranspiration (FAO Irrigation and Drainage Paper 56).*

## License

The code uses the [MIT License](LICENSE). The [county history](docs/history.md) and [landscape](docs/landscape.md) documentation describe third-party data sources, modifications and attribution.
