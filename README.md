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

### 24-Fire Historical California Wildfire Backtest Explorer (2003–2025)
*Interactive log-log observed vs. predicted scatter (`R² = 0.913`, `1.41×` median error, `100%` within factor-of-3 across 24 wildfires including the Jan 2025 Palisades & Eaton Fires) with per-regime accuracy breakdown, PyroCb indicators, and click-to-inspect map jumping.*

![24-Fire Historical California Wildfire Backtest](docs/screenshots/dashboard_24fire_backtest.png)

## Features

### Atmospheric Physics & Climate Modeling
- **Peer-Reviewed Thermodynamics**: Non-isothermal hypsometric barometric pressure, Bolton (1980) saturation vapor pressure / dew point / LCL / equivalent potential temperature ($\theta_e$), Stull (2011) wet-bulb temperature, Vapor Pressure Deficit (VPD), Rothfusz (1990) NWS Heat Index, and Environment Canada/NWS Wind Chill.
- **Solar Geometry & Evapotranspiration**: Spencer (1971) solar declination and equation of time, Kasten & Young (1989) optical air mass, Kasten & Czeplak (1980) cloud attenuation, surface energy balance (net radiation, sensible, latent, and ground heat fluxes), and hourly **FAO-56 Penman-Monteith** evapotranspiration ($ET_0$).
- **California Topography & 8 Climate Zones**: State boundary polygon masking, smooth analytical California Digital Elevation Model (Coast Ranges, Central Valley floor, Sierra Nevada crest, Cascades/Mt. Shasta, Transverse/Peninsular Ranges, Mojave Plateau, Death Valley down to -86 m), deterministic finite-difference slope and aspect, and 8 NOAA 1991–2020 calibrated climate zones.
- **California Weather Phenomena & CMIP6 Scenarios**: Temporally coherent AR(1) forecasts with support for **Santa Ana Winds**, **Diablo Winds** (with adiabatic Foehn warming/drying), **Atmospheric Rivers (AR4)**, **Heat Domes**, **Coastal Marine Layer**, and **CMIP6 SSP2-4.5 / SSP5-8.5 (2050 & 2100)** projections.

### Wildfire Risk & Fire Behavior Modeling
- **Canadian Forest Fire Weather Index (FWI) System** *(Van Wagner 1987)*: Fine Fuel Moisture Code (FFMC), Duff Moisture Code (DMC), Drought Code (DC), Initial Spread Index (ISI), Buildup Index (BUI), FWI, and Daily Severity Rating (DSR).
- **Operational Fire Weather Indices**: **Fosberg Fire Weather Index (FFWI)**, **Hot-Dry-Windy Index (HDW)** *(Srock et al. 2018)*, and official **NWS California Red Flag Warning** criteria detection.
- **Full Dead + Live Rothermel (1972) + Albini (1976) Spread, Van Wagner (1977) Crown Fire & Albini (1979) Spotting**: Multi-timelag dead (1h/10h/100h) + seasonal live woody fuel moisture, Scott & Burgan (2005) fuel models (`SH7`, `GR2`, `TU1`, `TU5`, `SH1`, `GR1`), passive/active crown fire transition (Cruz et al. 2005), wind-driven ember spotting, **Byram's Fireline Intensity** ($I_B$, kW/m), **Flame Length** ($L_f$, m), and **GeoJSON elliptical / 2D terrain perimeters**.
- **Physics-Informed ML Ensemble**: Blended `RandomForestRegressor` + `GradientBoostingRegressor` trained on physical FWI/FFWI/Rothermel fire-weather regimes ($R^2 > 0.95$ on held-out validation).

### Historical California Wildfire Backtest Accuracy (24 Fires, 2003–2025)
Validated via `python -m src.cli backtest` and `GET /api/v1/fire-risk/backtest` across **24 documented California wildfires** spanning 3.5 orders of magnitude (45-acre prescribed burn to 125,000-acre Park Fire, including the Jan 2025 Palisades & Eaton Fires):

- **$\log_{10}(\text{acres})$ $R^2$**: **0.913** | **Pearson $r$**: **0.978** | **Spearman $\rho$**: **0.891** | **Median Factor Error**: **1.41×**
- **Factor-of-2 Accuracy**: **83.3%** (20/24) | **Factor-of-3 Accuracy**: **100.0%** (24/24)
- **Risk Tier Accuracy**: **95.8%** | **NWS Red Flag Warning Accuracy**: **87.5%**

| California Fire Regime | Fires | Median Factor Error | Factor-of-2 | Factor-of-3 | Representative Events |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Offshore Wind-Driven (Santa Ana / Diablo)** | 9 | **1.18×** | 88.9% | 100% | Palisades & Eaton (2025), Camp & Woolsey (2018), Thomas & Tubbs (2017), Cedar (2003), Witch Creek (2007) |
| **Grass Fast-Movers** | 3 | **1.14×** | 100% | 100% | Park (2024), Valley (2015), Corral (2024) |
| **Plume-Dominated Timber (PyroCb / Haines 6)** | 7 | **1.56×** | 85.7% | 100% | Dixie & Caldor (2021), Creek (2020), Rim (2013), McKinney & Mosquito (2022), Carr (2018) |
| **Coastal & Foothill Brush** | 3 | **1.78×** | 100% | 100% | Mendocino Complex (2018), CZU Complex (2020), Line (2024) |
| **Low/Moderate Control Burns** | 2 | **2.44×** | — | 100% | Central Coast Marine Brush, Sierra Prescribed Burn |

### Homelab Observatory & Distributed Computing
- **Live Zero-Key Government Data Feeds**: Real-time ingestion from **NOAA/NWS (`api.weather.gov`)** METAR observations & active California alerts (Red Flag Warnings, Heat Advisories), **NIFC WFIGS** active California wildfires, and **USGS 3DEP** elevation queries — with automatic offline fallback.
- **Stateful Time-Series Persistence**: SQLAlchemy 2.0 ORM supporting **PostgreSQL** (Docker/k8s/Proxmox) with automatic **SQLite** fallback locally, tracking cumulative day-over-day Canadian FWI codes (`FFMC`, `DMC`, `DC`) across an entire fire season.
- **2D Terrain-Aware Fire Spread & Monte Carlo Ensembles**: Dijkstra minimum-arrival-time cellular Rothermel spread over California DEM terrain (with hourly shifting wind schedules) and N-member **Monte Carlo burn-probability contours** (10%, 50%, 90% GeoJSON envelopes).
- **Historical California Event Replays**: Hour-by-hour replay benchmarks for the **2018 Camp Fire**, **2018 Woolsey Fire**, **2020 August Complex**, and **Jan 2023 Atmospheric River**.
- **Parallel Celery Chord Tile Fan-Out**: Partitions California into spatial tiles and fans them out across multi-node Proxmox/k3s Celery workers in parallel (`POST /api/v1/climate/simulate-tiled`).
- **Native Rust Compute Kernel (`PyO3` + `Rayon`)**: Optional compiled Rust extension (`rust_core/` → `_ca_climate_core`, auto-built in Docker) accelerating California DEM evaluation, 2D Dijkstra fire spread (**22× faster**, 40,401 cells @ 50 m in ~6 ms), and zero-GIL multi-core **Rayon Monte Carlo ensembles** (**25×+ faster** on 2 cores, scaling linearly across homelab CPU cores) with exact numerical parity and transparent pure-Python fallback.
- **Interactive MapLibre + ECharts Observatory & Pre-Built Grafana**: React + TypeScript + Tailwind + shadcn/ui observatory at `/dashboard` with MapLibre GL JS smooth bilinear heatmaps, animated wind streamlines, 3D tilt, 2D fire time-lapse scrubber, Apache ECharts gauges & 24-fire backtest explorer, `Cmd+K` jump palette, and GeoJSON export, plus auto-provisioned Grafana dashboards (`docker/grafana/dashboards/california_climate.json`).
- **Homelab Alerting & Multi-Arch GHCR Images**: Free webhook notifications via **ntfy**, **Discord**, or **Home Assistant**, and automated `linux/amd64` + `linux/arm64` Docker image publishing to `ghcr.io/cole-dexter/california-climate-model`.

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

### 4. Kubernetes & Proxmox k3s Deployment

- **Standard Kubernetes**: See [`k8s/`](k8s/) and run `./k8s/deploy.sh`.
- **Proxmox k3s**: See [`proxmox/INSTALLATION_GUIDE.md`](proxmox/INSTALLATION_GUIDE.md) and [`proxmox/README.md`](proxmox/README.md).

---

## API Reference

### Live Government Feeds & Homelab Alerting (`/api/v1/live`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/live/observations` | Live NOAA/NWS METAR observations for California stations (`?persist=true` updates DB & daily FWI) |
| `GET` | `/api/v1/live/alerts` | Live NWS active California alerts (Red Flag Warnings, Heat Advisories, Wind/Flood) |
| `GET` | `/api/v1/live/wildfires` | Live active California wildfires from NIFC WFIGS |
| `GET` | `/api/v1/live/elevation/{lat}/{lon}` | Live USGS 3DEP terrain elevation (with analytical DEM fallback) |
| `POST` | `/api/v1/live/alerts/test` | Send a test notification to configured ntfy / Discord / Home Assistant webhooks |
| `GET` | `/api/v1/live/alerts/history` | Retrieve persisted homelab alert audit log |

### Climate, Replays & Distributed Tiling (`/api/v1/climate`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/climate/current/{lat}/{lon}` | Full atmospheric physics diagnostics (VPD, wet-bulb, $\theta$, $\theta_e$, LCL, solar GHI, FAO-56 $ET_0$, heat flux, stability, DEM slope/aspect) |
| `GET` | `/api/v1/climate/forecast/{lat}/{lon}` | Temporally coherent hourly forecast (`?hours=24&scenario=santa_ana`) |
| `GET` | `/api/v1/climate/replays` | List historical California extreme event replay benchmarks |
| `GET` | `/api/v1/climate/replays/{event_id}` | Replay `camp_fire_2018`, `woolsey_fire_2018`, `august_complex_2020`, or `atmospheric_river_2023` |
| `GET` | `/api/v1/climate/climate-zones` | All 8 NOAA-calibrated California climate zones |
| `GET` | `/api/v1/climate/stations` | 14 California NOAA stations with 1991–2020 climate normals |
| `GET` | `/api/v1/climate/scenarios` | Supported synoptic events & CMIP6 projection scenarios |
| `GET` | `/api/v1/climate/statewide-snapshot` | California-masked gridded surface weather snapshot |
| `POST` | `/api/v1/climate/simulate-tiled` | Parallel Celery chord tile fan-out across multi-node homelab workers |

### Wildfire Risk, 2D Spread & Monte Carlo (`/api/v1/fire-risk`)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/fire-risk/fwi/{lat}/{lon}` | Scenario-aware Canadian FWI, Fosberg FFWI, HDW, Red Flag Warning & ML ensemble risk |
| `GET` | `/api/v1/fire-risk/fwi-history/{station_id}` | Persisted day-over-day stateful Canadian FWI history from PostgreSQL/SQLite |
| `GET` | `/api/v1/fire-risk/quick-assessment/{lat}/{lon}` | Immediate wildfire risk assessment for custom weather parameters |
| `POST` | `/api/v1/fire-risk/spread-immediate` | Immediate Rothermel (1972) elliptical spread, Byram intensity, flame length & GeoJSON perimeter |
| `POST` | `/api/v1/fire-risk/spread-2d` | 2D terrain-aware cellular Rothermel spread with hourly shifting wind schedules & GeoJSON |
| `POST` | `/api/v1/fire-risk/monte-carlo` | N-member Monte Carlo ensemble burn-probability contours (10%, 50%, 90% GeoJSON) |
| `GET` | `/api/v1/fire-risk/vegetation-types` | California vegetation & Scott & Burgan (2005) fuel models |
| `GET` | `/api/v1/fire-risk/history` | Historical CAL FIRE wildfire incidents & annual statistics (2017–2024) |
| `GET` | `/api/v1/fire-risk/model-info` | ML ensemble validation metrics ($R^2$, RMSE) & feature list |

### Example Requests

```bash
# Atmospheric diagnostics for Lake Tahoe under an Atmospheric River
curl "http://localhost:8000/api/v1/climate/current/39.32/-120.14?scenario=atmospheric_river"

# Fire Weather Index under Santa Ana conditions in Southern California
curl "http://localhost:8000/api/v1/fire-risk/fwi/34.1408/-118.8062?scenario=santa_ana&month=10&days_since_rain=40"

# Rothermel elliptical fire spread with GeoJSON perimeter
curl -X POST "http://localhost:8000/api/v1/fire-risk/spread-immediate" \
  -H "Content-Type: application/json" \
  -d '{
    "ignition_latitude": 34.1408,
    "ignition_longitude": -118.8062,
    "temperature": 34.0,
    "humidity": 11.0,
    "wind_speed": 15.0,
    "wind_direction": 45.0,
    "vegetation_type": "chaparral",
    "time_hours": 6.0
  }'
```

---

## Project Structure

```text
california-climate-model/
├── src/
│   ├── api/                    # FastAPI app, middleware, routes & /dashboard UI
│   │   ├── main.py
│   │   ├── middleware.py       # Structured logging & Prometheus metrics
│   │   ├── routes/             # climate, fire_risk, health, metrics, tasks
│   │   └── static/dashboard.html
│   ├── climate/                # Core climate & atmospheric physics
│   │   ├── atmospheric_physics.py
│   │   ├── geography.py        # CA state polygon, analytical DEM, 8 climate zones
│   │   ├── models.py           # Pydantic v2 models & derived thermodynamics
│   │   └── weather_engine.py   # AR(1) forecasts, synoptic events & CMIP6 scenarios
│   ├── fire_risk/              # Wildfire science & behavior
│   │   ├── fire_indices.py     # Van Wagner FWI, Fosberg FFWI, HDW, Rothermel spread
│   │   └── fire_risk_engine.py # Risk assessment & physics-informed ML ensemble
│   ├── workers/                # Distributed Celery workers (climate, fire_risk, data)
│   ├── utils/                  # Pydantic Settings config, structlog, Prometheus
│   └── cli.py                  # Standalone Click CLI
├── data/                       # NOAA 1991-2020 station normals & CAL FIRE history
├── tests/                      # Unit, scientific validation & API integration tests
├── docker/                     # Entrypoint, Prometheus & Grafana provisioning
├── k8s/                        # Standard Kubernetes manifests
├── proxmox/                    # Proxmox k3s deployment guides & scripts
└── .github/workflows/ci.yml    # GitHub Actions CI (Python 3.10-3.12)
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