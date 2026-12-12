# California Climate Observatory 3.5

This release combines the five milestones following [3.0](upgrade-3.0.md). Python continues to serve the API, ingest observations, fit models and run the reference solver. The optional Rust extension is now 0.4.0. Both engines support the new deterministic spread settings.

## Start with a historical case

1. Open **Evidence → Fire progression**, select Woolsey and choose **Experimental 2D**. Advance to the third map. The same scale, clock and ignition point apply to both panels. Select **Show edge uncertainty** to see how excluding the mapped boundary affects the score.
2. Step back twice. The experimental result loses overlap on both earlier maps. Switch to Camp for a case in which all the methods missed most of the mapped fire. Use **Save GeoJSON** to inspect the geometry and sensitivity band in a GIS.
3. In **Map**, choose a fire replay and open **Terrain**. Switch between elevation, fuels and coverage. Move the hour to inspect the changing point weather over the same terrain. In **Workstation**, export the study before changing the model.
4. Under **Evidence → Overview**, choose a month and compare the three discovery scores. Open **Discovery** for individual station-months or **Weather** for individual forecast cycles.

## What shipped

| Milestone | Where to find it |
| --- | --- |
| 3.1 | [Regional discovery calibration](calibration.md), seasonal comparison, block uncertainty intervals, coverage and reporting flags, and separate [prospective scores](prospective.md). |
| 3.2 | [Timed perimeter and photo comparisons](perimeter-validation.md), arrival intervals, [RAWS, SNOTEL and VIIRS](field-observations.md), and opt-in [fuel moisture, wind and ember experiments](grid-physics.md). |
| 3.3 | [Weather verification and nine environmental sources](hazard-evidence.md). Seven online integrations cover MRMS precipitation, watershed boundaries, streamflow, GEFS, AirNow, HRRR-Smoke and USGS debris-flow assessments. NASA SMAP and MTBS require operator-installed files. |
| 3.4 | [Rust spread updates, adaptive cell size and incremental calculations](grid-physics.md), optional process parallelism, persistent input caching and a [CUDA benchmark](gpu.md). |
| 3.5 | [Terrain and atmosphere](terrain.md), paired maps, boundary sensitivity, playback, source health, model review and [import of 3.0 and 3.5 studies](study-import.md). |

## Results and decisions

All comparisons use identical eligible cases for the competing models within a study. Lower Brier score and mean absolute error are better. Higher overlap is better. Station-days, map updates, mapped cells and station-hours are different units of evidence.

| Experiment | Historical result | Decision |
| --- | --- | --- |
| Discovery on 4,109 station-days, Jan–Nov 2026 | Brier score fell from 0.16362 to 0.15292. The station-by-month baseline scored 0.16709. Nine of 13 scored stations improved. The trial predicted 30.78% against 26.99% observed. | Hold. Bias exceeds the three-percentage-point research limit. |
| Two 2018 fires with three maps each | Mean overlap went from 0.42% to 0.39% for Camp and from 26.44% to 23.57% for Woolsey. The last Woolsey update alone rose from 29.17% to 37.09%. All four methods missed all 19 Camp photo cells by report time. | Hold. The trial must beat both the current grid and the radial reference on each fire. |
| Wind ≥9 m/s, 5,914 matched station-hours | Error fell from 1.4532 to 1.4128 m/s. Hits went from 74 to 87 of 254. False alarms went from 84 to 89. | Require an independent test. Two previously detected hours were lost. |
| Rain ≥12.7 mm/h, same hours | Error fell from 0.2958 to 0.2844 mm/h. Hits fell from one to zero of eight. | Hold. Lower average error obscures a loss of heavy-rain detection. |

The weather trial uses 15 test cycles with expanding training history. It is a subset of the 22-cycle, 8,686-hour [threshold study](hazard-validation.md). A correction must improve both absolute error and critical success index, have a positive hit count and avoid increasing total misses versus both raw HRRR and prior-day persistence. The dashboard reports individual gains and losses too.

The thresholds are research choices. No retrospective result can change the default. Before promoting any change, freeze it and compare against the current model and a simple reference on independent events. Check regional coverage, missed extremes, false alarms and uncertainty. The local discovery scorecard can collect new cases. Prospective validation requires actual future forecasts and later reports. The six GeoMAC timestamps describe map creation. Airport weather, incident timing, incomplete mapping and 600 m cells all limit interpretation. Use official sources for safety decisions.

## Reproduce the results

From the repository root in an installed environment, run

```sh
python -m src.cli backtest --output validation.json
python -m pytest tests -q
python -m scripts.benchmark_grid_physics --repeats 5
python -m scripts.benchmark_gpu
```

The deterministic report includes the prior 3.0 sections plus `calibration`, `perimeters`, `forecast_skill` and `candidate_checks`. It excludes the mutable local prospective database. The dashboard reads the same studies. Check `GET /api/v1/status` for the engine in use.

A five-request Camp sequence took a median 75.40 ms with fresh Rust solves and 49.34 ms with incremental updates on the test host. Python took 2,151.60 and 540.65 ms respectively. The [benchmark](grid-physics.md#reproduce-offline) checks that the output stays the same. Adaptive refinement can increase computation time. The GPU test covers reduction of simulated burn masks only. CUDA was unavailable on the release host, so there is no measured GPU speedup.

## Upgrade

Back up the database, preserve the environment and follow the [installation instructions](../README.md#quick-start). Reinstall Python dependencies and rebuild the frontend together. Rebuild the optional Rust extension or Docker image to enable the new native kernels. Version 3.5 uses the 3.0 schema and does not fabricate experimental forecasts for earlier rows. Invalid issuance or verification times are excluded on both scorecards. The [prospective commands](prospective.md) are opt-in. No service is scheduled by the upgrade.

- **Input cache.** Set `CLIMATE_CACHE_DIR` to a private, writable local directory outside the repository. It stores up to 128 products of up to 4 MiB each in SQLite. Time limits are one minute for point weather, one hour for forecast grids and one day for remote terrain bands. Hashed keys cannot conceal coordinates in returned data. Corrupt or inaccessible entries are treated as misses.
- **Scenario comparisons.** Fixed-calendar comparisons reuse up to 32 sets of 25 hourly frames per process. `CLIMATE_COMPARISON_WORKERS` accepts 1–4 workers. The default is one. On the test host a nine-scenario sweep took about 11 ms serially and 14 ms with two warm workers. Replaying cached frames took about 0.2 ms. Benchmark on the deployment hardware before increasing workers.
- **Data and deployment.** See [Compose and Proxmox](deployment-3.5.md) for optional volume mounts, `CA_HAZARD_DATA_DIR`, K3s image refresh and the Longhorn prerequisite. This version sources RAWS observations from NWS. Field observations and site products supply context and keep their own timestamps. They do not silently replace weather in saved runs.
- **Study files.** Import preserves the saved values. A fresh solve with the saved weather can differ if fuel inputs, terrain or the engine changed. Loading controls refreshes inputs. A saved study may include precise locations, so review the file before sharing it.
