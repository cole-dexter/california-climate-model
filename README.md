# California Climate Model

A physics-based California climate simulation, atmospheric diagnostics, wildfire risk assessment, and surface fire spread modeling platform built with Python, FastAPI, scikit-learn, Celery, Redis, and Kubernetes.

[![CI](https://github.com/cole-dexter/california-climate-model/actions/workflows/ci.yml/badge.svg)](https://github.com/cole-dexter/california-climate-model/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)

## Visual Preview

### Interactive California Climate & Wildfire Observatory (`/dashboard`)
*Built with React, TypeScript, Tailwind CSS, shadcn/ui, MapLibre GL JS, and Apache ECharts — featuring a smooth bilinear statewide Temperature / VPD heatmap, animated wind streamlines, 3D camera tilt, FWI / Fosberg FFWI radial gauges, 24-hour AR(1) atmospheric forecast, 12 km downwind DEM terrain elevation cross-section, side-by-side CMIP6 scenario comparison, `Cmd+K` station jump palette, and zero-key OpenStreetMap / Esri basemaps.*

![Santa Ana Red Flag Warning & Monte Carlo Fire Spread](docs/screenshots/dashboard_santa_ana_monte_carlo.png)

### 2018 Camp Fire Historical Replay & 2D Terrain Time-Lapse Scrubber
*Hour-by-hour Canadian FWI, wind speed, and flame length replay over the Paradise / Jarbo Gap terrain with animated 2D Dijkstra-marching Rothermel fire spread isochrones (`Play` scrubber) and steep downwind canyon elevation profile.*

![2018 Camp Fire Replay & 2D Terrain Spread](docs/screenshots/dashboard_camp_fire_replay.png)

### 32-Fire Historical California Wildfire Backtest Explorer (2003–2025)
*Interactive log-log observed vs. predicted scatter (`R² = 0.868`, `Pearson r = 0.976`, `Spearman ρ = 0.897`, `100%` within factor-of-3 across 32 wildfires including the Jan 2025 Palisades & Eaton Fires) with per-regime accuracy breakdown, PyroCb indicators, and click-to-inspect map jumping.*

![32-Fire Historical California Wildfire Backtest](docs/screenshots/dashboard_24fire_backtest.png)

## Features

### Atmospheric Physics & Climate Modeling
- **Peer-Reviewed Thermodynamics**: Non-isothermal hypsometric barometric pressure, Bolton (1980) saturation vapor pressure / dew point / LCL / equivalent potential temperature ($\theta_e$), Stull (2011) wet-bulb temperature, Vapor Pressure Deficit (VPD), Rothfusz (1990) NWS Heat Index, and Environment Canada/NWS Wind Chill.
- **Solar Geometry & Evapotranspiration**: Spencer (1971) solar declination and equation of time, Kasten & Young (1989) optical air mass, Kasten & Czeplak (1980) cloud attenuation, surface energy balance (net radiation, sensible, latent, and ground heat fluxes), and hourly **FAO-56 Penman-Monteith** evapotranspiration ($ET_0$).
- **California Topography & 8 Climate Zones**: State boundary polygon masking, smooth analytical California Digital Elevation Model (Coast Ranges, Central Valley floor, Sierra Nevada crest, Cascades/Mt. Shasta, Transverse/Peninsular Ranges, Mojave Plateau, Death Valley down to -86 m), deterministic finite-difference slope and aspect, and 8 NOAA 1991–2020 calibrated climate zones.
- **California Weather Phenomena & CMIP6 Scenarios**: Temporally coherent AR(1) forecasts with support for **Santa Ana Winds**, **Diablo Winds** (with adiabatic Foehn warming/drying), **Atmospheric Rivers (AR4)**, **Heat Domes**, **Coastal Marine Layer**, and **CMIP6 SSP2-4.5 / SSP5-8.5 (2050 & 2100)** projections.

### Wildfire Risk & Fire Behavior Modeling
- **Canadian Forest Fire Weather Index (FWI) System** *(Van Wagner 1987)*: Fine Fuel Moisture Code (FFMC), Duff Moisture Code (DMC), Drought Code (DC), Initial Spread Index (ISI), Buildup Index (BUI), FWI, and Daily Severity Rating (DSR).
- **Operational Fire Weather Indices**: **Fosberg Fire Weather Index (FFWI)**, **Hot-Dry-Windy Index (HDW)** *(Srock et al. 2018)*, and official **NWS California Red Flag Warning** criteria detection.
- **Full Dead + Live Rothermel (1972) + Albini (1976) Spread, Van Wagner (1977) Crown Fire & Albini (1979) Spotting**: Multi-timelag dead (1h/10h/100h) + seasonal live woody fuel moisture, Scott & Burgan (2005) fuel models (`SH7`, `GR2`, `TU1`, `TU5`, `SH1`, `GR1`), passive/active crown fire transition (Cruz et al. 2005), wind-driven 2D ember spotting jumps, **Byram's Fireline Intensity** ($I_B$, kW/m), **Flame Length** ($L_f$, m), and **16-direction anisotropic 2D terrain perimeters**.
- **Physics-Informed ML Ensemble**: Blended `RandomForestRegressor` + `GradientBoostingRegressor` trained on physical FWI/FFWI/Rothermel fire-weather regimes ($R^2 > 0.95$ on held-out validation).

### Historical California Wildfire Backtest Accuracy (32 Fires, 2003–2025)
Validated via `python -m src.cli backtest` and `GET /api/v1/fire-risk/backtest` across **32 documented California wildfires** spanning 3.5 orders of magnitude (45-acre prescribed burn to 150,000-acre North Complex Bear Fire blowup, including the Jan 2025 Palisades & Eaton Fires):

- **$\log_{10}(\text{acres})$ $R^2$**: **0.868** | **Pearson $r$**: **0.976** | **Spearman $\rho$**: **0.897** | **Median Factor Error**: **1.73×**
- **Factor-of-2 Accuracy**: **78.1%** (25/32) | **Factor-of-3 Accuracy**: **100.0%** (32/32)
- **Risk Tier Accuracy**: **96.9%** | **NWS Red Flag Warning Accuracy**: **84.4%**

### Homelab Observatory & Distributed Computing
- **Live Zero-Key Government & Public Data Feeds**: Real-time ingestion from **Open-Meteo (`api.open-meteo.com`)** HRRR/GFS point weather & 7-day fire outlook, **Open-Meteo Air Quality** (live PM2.5, PM10, US AQI, smoke aerosols), **CAL FIRE Public Incident GeoJSON**, **NOAA/NWS (`api.weather.gov`)** METAR observations & active California alerts, **NIFC WFIGS** active wildfires, and **USGS 3DEP** elevation — all 100% free with automatic offline fallback.
- **Stateful Time-Series Persistence**: SQLAlchemy 2.0 ORM supporting **PostgreSQL** (Docker/k8s/Proxmox) with automatic **SQLite** fallback locally, tracking cumulative day-over-day Canadian FWI codes (`FFMC`, `DMC`, `DC`) across an entire fire season.
- **16-Direction 2D Terrain Fire Spread, Ember Spotting & Monte Carlo Ensembles**: Anisotropic 16-connected Dijkstra cellular Rothermel spread over California DEM terrain with Albini (1979) downwind ember-spotting jumps, diurnal weather coupling, and N-member **Monte Carlo burn-probability contours** (10%, 50%, 90% GeoJSON envelopes).
- **Historical California Event Replays**: Hour-by-hour replay benchmarks for the **2018 Camp Fire**, **2018 Woolsey Fire**, **2020 August Complex**, and **Jan 2023 Atmospheric River**.
- **Parallel Celery Chord Tile Fan-Out**: Partitions California into spatial tiles and fans them out across multi-node Proxmox/k3s Celery workers in parallel (`POST /api/v1/climate/simulate-tiled`).
- **Native Rust Compute Kernel (`PyO3` + `Rayon`)**: Compiled Rust extension (`rust_core/` → `_ca_climate_core`, auto-built in Docker) accelerating California DEM evaluation, 16-direction 2D Dijkstra fire spread (**22× faster**, 40,401 cells @ 50 m in ~6 ms), 2D ember spotting, and zero-GIL multi-core **Rayon Monte Carlo ensembles** (**25×+ faster** on 2 cores, scaling linearly across homelab CPU cores) with exact numerical parity and transparent pure-Python fallback.
- **Interactive MapLibre + ECharts Observatory & Pre-Built Grafana**: React + TypeScript + Tailwind + shadcn/ui observatory at `/dashboard` with a **Live Real-Time California Mode** toggle, Rust Engine Telemetry pill, smooth bilinear heatmaps, animated wind streamlines, 3D tilt, 2D ember spotting + nested isochrone time-lapse scrubber, live PM2.5/US AQI + 7-day Fire Danger outlook, 32-fire backtest explorer, `Cmd+K` jump palette, and GeoJSON export, plus auto-provisioned Grafana dashboards (`docker/grafana/dashboards/california_climate.json`).
- **Homelab Alerting & Native Multi-Arch GHCR Images**: Free webhook notifications via **ntfy**, **Discord**, or **Home Assistant**, and automated native `linux/amd64` + `linux/arm64` Docker image publishing to `ghcr.io/cole-dexter/california-climate-model`.

---

## Quick Start

### 1. Local Installation (Standalone API, Dashboard & CLI)

```bash
git clone https://github.com/cole-dexter/california-climate-model.git
cd california-climate-model
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Start the API and interactive Observatory (build the React frontend once with `cd frontend && npm ci && npm run build`, or run via Docker Compose where it builds automatically):
```bash
uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
```

Open in your browser:
- **Interactive Climate & Wildfire Observatory**: `http://localhost:8000/dashboard`
- **OpenAPI Swagger Docs**: `http://localhost:8000/docs`
- **Prometheus Metrics**: `http://localhost:8000/metrics/`

### 2. Command-Line Interface

Run simulations directly from the terminal (no Redis/Docker required):

```bash
# Full atmospheric physics diagnostics for San Francisco
python -m src.cli diagnostics --lat 37.7749 --lon -122.4194 --scenario baseline

# Canadian FWI, Fosberg FFWI, and Red Flag Warning under a Santa Ana wind event in Malibu
python -m src.cli fire-risk --lat 34.1408 --lon -118.8062 --scenario santa_ana --month 10 --days-since-rain 35

# 6-hour Rothermel elliptical fire spread & Byram intensity in Paradise / Sierra Foothills
python -m src.cli spread --lat 39.8103 --lon -121.4358 --scenario diablo_wind --hours 6
```

### 3. Full Homelab Stack with Docker Compose

```bash
cp env.example .env
# Optional: set NTFY_URL, DISCORD_WEBHOOK_URL, or ALERT_WEBHOOK_URL in .env
docker compose up -d --build
```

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

Configure custom California addresses (e.g. Home, Cabin, Family) in `/dashboard` → **Homelab & Live Feeds** (or via `/api/v1/monitors`). Each address is geocoded with zero-key **OpenStreetMap Nominatim** and starts with incident-specific default alert ranges (all customizable per address):

| Incident Type | Default Range | Purpose |
| :--- | :---: | :--- |
| **Active Wildfire (CAL FIRE / NIFC)** | **`25 miles`** | Early evacuation prep for fast-moving Santa Ana / Diablo wind runs |
| **Red Flag Warning / Extreme Fire Weather** | **`35 miles`** | County/basin-scale offshore wind & critical fire-weather hazards |
| **Wildfire Smoke / Air Quality** | **`50 miles`** (`US AQI ≥ 100`) | Downwind PM2.5 smoke plume alerts |
| **Heat Dome / Atmospheric River** | **`30 miles`** | Mesoscale storm & extreme heat corridors |

**Supported Notification & Smart-Home Channels** (configure in `.env` — see [`env.example`](env.example)):
- **Home Assistant**: Native REST `notify.*` integration with **iOS/Android Critical Alerts** (bypasses Do Not Disturb on `extreme` severity) + `california_climate_alert` event bus. Ready-to-paste automation blueprint in [`integrations/home-assistant/california_climate_automations.yaml`](integrations/home-assistant/california_climate_automations.yaml).
- **Apple HomeKit (Homebridge Plugin)**: Zero-dependency plugin in [`integrations/homebridge-california-climate/`](integrations/homebridge-california-climate/README.md) exposing each monitored address in Apple Home as a native **Smoke Sensor**, **Air Quality Sensor (PM2.5)**, **Temperature/Humidity Sensor**, and **Red Flag Warning Sensor**.
- **ntfy, Discord & Slack**: Self-hosted or `ntfy.sh` push alerts, Discord rich embeds, and Slack Block Kit cards.
- **Apprise Universal Router**: Set `APPRISE_URLS` to route alerts to **80+ services** (Telegram, Pushover, Gotify, Email/SMTP, Matrix, Signal, etc.) in one line.

### 5. Optional Local Rust Kernel Build & Kubernetes / Proxmox k3s

- **Rust Compute Kernel (optional locally; auto-built in Docker)**:
  ```bash
  pip install maturin
  maturin build --release --manifest-path rust_core/Cargo.toml -i python3
  pip install --force-reinstall rust_core/target/wheels/ca_climate_core-*.whl
  ```
- **Standard Kubernetes**: See [`k8s/`](k8s/) and run `./k8s/deploy.sh`.
- **Proxmox k3s**: See [`proxmox/INSTALLATION_GUIDE.md`](proxmox/INSTALLATION_GUIDE.md) and [`proxmox/README.md`](proxmox/README.md).

---

## API Reference

### Monitored Alert Addresses (`/api/v1/monitors`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/monitors/defaults` | Recommended incident-specific default alert ranges & rationale |
| `GET` | `/api/v1/monitors` | List all saved monitored addresses & radius preferences |
| `POST` | `/api/v1/monitors` | Add a monitored address (auto-geocodes via zero-key OSM Nominatim) |
| `PATCH` | `/api/v1/monitors/{id}` | Update wildfire/Red Flag/smoke/heat radii, AQI threshold, or enabled state |
| `DELETE` | `/api/v1/monitors/{id}` | Remove a monitored address |
| `POST` | `/api/v1/monitors/{id}/evaluate` | Evaluate active threats for one address (`?send_notifications=true`) |
| `POST` | `/api/v1/monitors/evaluate-all` | Sweep all enabled addresses (ideal for Home Assistant / Homebridge / cron) |

### Live Zero-Key Feeds & Homelab Alerting (`/api/v1/live`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/live/point-weather/{lat}/{lon}` | Live Open-Meteo HRRR/GFS weather & 7-day fire-weather outlook |
| `GET` | `/api/v1/live/air-quality/{lat}/{lon}` | Live Open-Meteo US AQI, PM2.5, PM10, dust & smoke aerosols |
| `GET` | `/api/v1/live/calfire-incidents` | Live active California wildfires from CAL FIRE Public GeoJSON |
| `GET` | `/api/v1/live/observations` | Live NOAA/NWS METAR observations (`?persist=true` updates DB & daily FWI) |
| `GET` | `/api/v1/live/alerts` | Live NWS active California alerts (Red Flag Warnings, Heat, Wind, Flood) |
| `GET` | `/api/v1/live/wildfires` | Live active California wildfires from NIFC WFIGS |
| `GET` | `/api/v1/live/elevation/{lat}/{lon}` | Live USGS 3DEP terrain elevation (with analytical DEM fallback) |
| `GET` | `/api/v1/live/alerts/channels` | List all configured notification channels (HA, ntfy, Discord, Slack, Apprise) |
| `POST` | `/api/v1/live/alerts/test` | Send a test notification to all configured channels |
| `GET` | `/api/v1/live/alerts/history` | Retrieve persisted homelab alert audit log |

### Climate, Replays & Distributed Tiling (`/api/v1/climate`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/climate/current/{lat}/{lon}` | Full atmospheric physics diagnostics (VPD, wet-bulb, $\theta$, $\theta_e$, LCL, solar GHI, FAO-56 $ET_0$, DEM slope/aspect) |
| `GET` | `/api/v1/climate/forecast/{lat}/{lon}` | Temporally coherent hourly forecast (`?hours=24&scenario=santa_ana`) |
| `GET` | `/api/v1/climate/compare-scenarios/{lat}/{lon}` | Side-by-side Baseline vs. Santa Ana vs. Heat Dome vs. CMIP6 SSP2-4.5/SSP5-8.5 |
| `GET` | `/api/v1/climate/elevation-profile/{lat}/{lon}` | Downwind 12 km California DEM elevation & vegetation cross-section |
| `GET` | `/api/v1/climate/replays/{event_id}` | Replay `camp_fire_2018`, `woolsey_fire_2018`, `august_complex_2020`, or `atmospheric_river_2023` |
| `GET` | `/api/v1/climate/statewide-snapshot` | California-masked gridded surface weather snapshot |
| `POST` | `/api/v1/climate/simulate-tiled` | Parallel Celery chord tile fan-out across multi-node homelab workers |

### Wildfire Risk, 16-Dir 2D Spread, Monte Carlo & Backtest (`/api/v1/fire-risk`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/fire-risk/fwi/{lat}/{lon}` | Scenario-aware Canadian FWI, Fosberg FFWI, HDW, Red Flag Warning & ML ensemble risk |
| `GET` | `/api/v1/fire-risk/fwi-history/{station_id}` | Persisted day-over-day stateful Canadian FWI history from PostgreSQL/SQLite |
| `POST` | `/api/v1/fire-risk/spread-immediate` | Dead+Live Rothermel + Van Wagner Crown Fire + Albini Spotting & GeoJSON perimeter |
| `POST` | `/api/v1/fire-risk/spread-2d` | Rust-accelerated 16-dir 2D terrain Dijkstra spread, ember spotting & hourly isochrones |
| `POST` | `/api/v1/fire-risk/monte-carlo` | Rayon-parallelized N-member Monte Carlo burn-probability contours (10%, 50%, 90% GeoJSON) |
| `GET` | `/api/v1/fire-risk/backtest` | 32-fire historical California wildfire backtest (2003–2025) with per-regime accuracy |
| `GET` | `/api/v1/fire-risk/model-info` | ML ensemble validation metrics ($R^2$, RMSE) & feature list |

---

## Project Structure

```text
california-climate-model/
├── src/
│   ├── api/                    # FastAPI app, middleware & routes (climate, fire_risk, live, monitors, tasks)
│   ├── climate/                # Atmospheric physics, analytical CA DEM, 8 zones, AR(1) & CMIP6 engine, replays
│   ├── fire_risk/              # Canadian FWI, Dead+Live Rothermel, Van Wagner Crown Fire, 2D spread & 32-fire backtest
│   ├── data_ingestion/         # Zero-key Open-Meteo, CAL FIRE, NOAA/NWS, NIFC WFIGS & USGS 3DEP feeds
│   ├── db/                     # SQLAlchemy 2.0 ORM (PostgreSQL / SQLite) for FWI state, alerts & monitored addresses
│   ├── workers/                # Distributed Celery workers & chord tile fan-out
│   ├── utils/                  # Multi-channel alerting (HA, ntfy, Discord, Slack, Apprise), geocoder & Prometheus
│   └── cli.py                  # Standalone Click CLI
├── rust_core/                  # Native Rust (PyO3 + Rayon) 16-dir Dijkstra, 2D spotting & DEM acceleration kernel
├── frontend/                   # React + TypeScript + Tailwind + shadcn/ui + MapLibre GL JS + Apache ECharts Observatory
├── integrations/
│   ├── homebridge-california-climate/  # Apple HomeKit / Homebridge dynamic platform plugin
│   └── home-assistant/                 # Home Assistant Critical Alert & automation YAML blueprint
├── data/                       # NOAA 1991-2020 normals & 32-fire historical California wildfire benchmarks
├── tests/                      # 30 unit, scientific validation, Rust parity & API integration tests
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
ruff check src/ tests/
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

MIT License — see [LICENSE](LICENSE) for details.