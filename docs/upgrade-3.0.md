# California Climate Observatory 3.0

## Roadmap and scope

| Milestone | What shipped |
|---|---|
| [2.3–2.4](upgrade-2.4.md) | Live feed status, probability masks, regression tests, mobile map, scenario comparison and synchronized clocks |
| [2.5–2.7](upgrade-2.7.md) | Real terrain, LANDFIRE fuels, historical weather, discovery and final-size studies, environmental observations and hazard indicators |
| [2.8](upgrade-2.8.md) | Rust acceleration of simultaneous starts, terrain, ensembles, statewide indicators and historical runs |
| 2.9, included in 3.0 | CAL FIRE update timing, 40 m versus 120 m footprints, matched HRRR weather checks, separate discovery-size experiments and prospective scoring |
| 3.0 | One workstation for the selected location, weather hour, county history, hazard outlook, spread, comparisons and study exports |

## Upgrade

Keep the existing configuration and database. Back up the database before upgrading. Startup creates the new `discovery_forecasts` table if absent. Existing station, moisture and monitor data are unchanged. The table requires create-table permission on first use. The Python API remains under `/api/v1`.

**Docker Compose** now requires `POSTGRES_PASSWORD` and `GF_SECURITY_ADMIN_PASSWORD` in your private `.env` or shell. For existing volumes, use the current service credentials. If you used any previous example value, rotate it in the running service and set the matching value in your environment before restarting. Changing environment variables alone does not reset an existing database or Grafana account. Run `docker compose config --quiet` and then `docker compose up -d --build`. For Kubernetes and Proxmox, provision the [cluster secrets](../k8s/README.md) before deployment. Local SQLite needs neither password.

For a checkout with Python 3.12 and Node 22, run the following from the repository root. The [README](../README.md#quick-start) covers a fresh virtual environment and Docker.

```sh
python -m pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 3000
```

The optional Rust extension remains at 0.3.0. Install it using `python -m pip install ./rust_core` with a Rust toolchain before launching the API. The Python fallback supports all studies. WebGL 2 is required for the interactive map. Current feeds and external tiles require internet access.

## Compare two runs

1. Open [a Butte County baseline](http://127.0.0.1:3000/dashboard/?view=workstation&scenario=baseline&lat=39.8103&lon=-121.4358&month=10&members=512). Use the hour controls to select a time. The county chart shows annual anomalies against 1991–2020. County boundaries are simplified and approximate.
2. Enter a name and choose **Save run**. Change to Diablo winds while holding the other settings fixed. The saved and current columns show weather, Canadian FWI and modeled area. A Monte Carlo run reports its median area. Check the grid warnings before comparing runs.
3. Choose **Export study** to keep the current weather, settings, hazard inputs, county history and spread output, including geometry. The JSON stores metric weather and acres regardless of the display setting. Share the file only if you intend to share the coordinates and inputs.
4. **Reopen** loads the saved settings and recalculates. The browser stores up to 12 summaries on this origin. They are local to the browser profile and can be removed individually. Clearing site storage also removes them. Current weather, updated terrain and future model versions can give different answers.
5. **View map**, **Climate history** and **Open outlook** carry the location through. The hazard link carries the timeline hour as well. Manual site assumptions in the Hazards view remain confined to that view. A weather-only atmospheric river replay has no fire estimate. Missing live observations never trigger a substitute simulation.

## Review the evidence

Run `python -m src.cli backtest --output validation.json` for a reproducible offline export. The original `growth`, `discovery` and `final_size` sections reproduce 2.8. The additional sections cover different samples and answer separate questions.

| View | What to look for |
|---|---|
| [Report timing](report-timing.md) | 23 updates from six fires with matched weather. The 2.18× station median uses different targets and time windows from the original 30-fire result of 9.96×. |
| [Resolution](resolution-study.md) | Three fires, two terrain sources and two cell sizes. Compare area and overlap at hour two, before any of the twelve footprints reaches a grid boundary. |
| [Hazard forecast validation](hazard-validation.md) | Six indicator thresholds, false alarms, misses, coverage and a previous-day baseline on the same station-hours. |
| [Discovery size](severity.md) | Separate tests for incident size on fires marked out. The optional estimate showed no clear advantage over acreage alone. |
| [Station skill](prospective.md) | Historical weather improved Brier loss at 11 of 13 eligible stations. The separate prospective scorecard starts empty and uses the local database. |

Research only. The new comparisons do not establish accuracy for an ongoing emergency. Follow local authorities for safety decisions.
