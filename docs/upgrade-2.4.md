# Upgrading to Observatory 2.4

This release combines the 2.3 correctness fixes with the 2.4 dashboard and climate tools. It keeps the existing SQLite or PostgreSQL tables. Back up your monitor database and configuration before updating a running service.

## Install or update

From the source checkout, activate your Python environment and run the following commands. Rebuild the React bundle before restarting the API. Existing Docker installations can instead use `docker compose up -d --build`.

```sh
python -m pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

The dashboard is at [localhost:8000/dashboard](http://localhost:8000/dashboard). MapLibre needs WebGL 2. Without a frontend build, the API serves a smaller fallback page. The prebuilt Python wheel includes the dashboard assets and the offline data files. Install it in a clean virtual environment and run `climate-api` from a writable directory.

The Python engine works on its own. If you use the native engine, rebuild **ca-climate-core 0.2.0** from the same checkout. The new interface sends complete grids to the kernel. An older extension lacks the new methods and the grid solver will use Python.

```sh
python -m pip install maturin
maturin build --locked --release --manifest-path rust_core/Cargo.toml -i python
python -m pip install --force-reinstall rust_core/target/wheels/ca_climate_core-0.2.0-*.whl
```

## Changes to check in integrations

| Area | What changed |
| --- | --- |
| Fire weather | Use `critical_fire_weather` for a modeled threshold. Old nested `fire_indices.red_flag_warning` values still carry the modeled flag for compatibility. To check for official alerts, query `/api/v1/live/alerts?latitude=34.1408&longitude=-118.8062`, require a live status and check the event and expiry. |
| Live data | Check `status` before reading values. Weather fallbacks have an empty live timeline. AQI and incident counts can be null. Keep incomplete checks visible and retain confirmed alerts from working feeds. Update Homebridge alongside the API. |
| Monitors | The wildfire radius applies to incidents. Other hazards use the selected point. Use the minimum modeled danger and AQI threshold controls in Monitors. |
| Spread output | Accept Polygon, MultiPolygon and null geometry. Display probability **thresholds** separately from area **percentiles**. Old Python probability maps can undercount burned cells. Regenerate saved results from the original inputs. |
| Backtest | `summary.risk_level_accuracy_pct` now counts exact matches. Use `risk_level_within_one_pct` for the previous, more permissive definition. The expected risk label no longer sets the containment factor. |
| PostgreSQL | Use a `postgresql+psycopg://` connection URL with the included psycopg 3 driver. Update externally managed connection strings accordingly. |

See the [source and timing notes](observatory-weather.md), [fuel coverage and recorded fire boundaries](landscape.md) and [county archive methods](history.md) for data limitations. For emergency decisions, follow official local guidance.
