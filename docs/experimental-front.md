# Observatory 4 development preview

The stable workstation still uses the existing solver. The Terrain view adds an optional local scenario. Select the ignition point, choose the scenario controls and step through the hourly overlay. The displayed fraction counts simulated members reaching a cell by that hour. Members vary stochastic spotting only. Identical inputs without spotting give identical runs. Fractions have no calibrated probability interpretation.

## Local front

POST `/api/v1/terrain/front` with the hourly hazard timeline, latitude and longitude. Use the OpenAPI form at `/docs` for request schemas. Supply 1–12 consecutive offset-aware hours with wind speed and direction, temperature, humidity and precipitation. The grid has 65 rows from north to south, each ordered west to east. Set `cell` to 120 or 40 metres and `year` to 2016 or 2025. Finer sampling reduces the domain to 2.6 km across. It cannot resolve features missing from the source. Choose one or five members. Check `clipped`, missing fuel and off-grid ember counts before interpreting extent. History describes the first member. Missing fuel blocks travel.

The level set uses upwind transport, terrain gradients, tabulated fire behavior, evolving moisture and a crown indicator. Weather and moisture are summarized by fuel class for the rate table. Wind varies locally. The optional `feedback` term approximates inflow around recent burning. The `spotting` option samples downwind ignitions at 15-minute intervals, capped at 8 km. Barriers block continuous spread but embers can cross them. Consumption is an exponential proxy. These assumptions cannot resolve building ignition or coupled plume dynamics.

### Direction, spotting and hourly growth

These controls are off by default. They change the local preview only.

| Control | Calculation and limits |
|---|---|
| `elliptical` | Construct an ellipse of possible local spread velocities aligned with the wind. The along-wind center is half the difference of the head and backing rates. The semiaxes use their half sum and the flank rate. Apply the local slope bias and maximize the upwind derivative across 16 sampled velocities and rest. The angular discretization approximates the continuous ellipse. |
| `wind_following` | Requires `spotting`. A midpoint step samples bilinearly interpolated wind along each path, with a fixed angular perturbation, 80% wind speed, at most 15 s or half a cell per step, a 480 s flight limit and an 8 km path limit. A particle that leaves the tile cannot re-enter. Carry unfinished flights and the 180 s ignition delay across forcing changes. Ignition is applied at a quarter-hour boundary. There is no explicit lofting, plume or ember cooling model. |
| `growth_threshold_ha_h` | Positive user-specified marker in hectares per hour. Omit it to disable counting. Each history row gives the number of members meeting or exceeding the marker for that hour. It has no prescribed safety meaning. |

Growth excludes the starting cells. The bar chart uses the median newly reached area per hour. The first run also reports `max_advance_m`, the largest change in projected extent across eight compass directions. Bearings increase clockwise from north. Ties and zero advance have a null bearing. Detached spots can move the outer extent. A clipped grid can undercount growth. The bearing is a discrete description of the footprint, and cannot identify the path or speed of a particular flame front.

## Optional local files

Point weather and initial moisture of 6% dead and 80% live are defaults. To use gridded files, set `CLIMATE_FRONT_DIR` in the server environment. For example, from the project root with numcodecs installed, prepare one historical tile with

```sh
export CLIMATE_FRONT_DIR="$PWD/front-inputs"
mkdir -p "$CLIMATE_FRONT_DIR"
python -m scripts.archive_hrrr_fields 2018-11-08T12:00:00+00:00 39.8103 -121.4358 "$CLIMATE_FRONT_DIR/forecast.npz"
```

Set `spatial` to true with matching center and resolution. Each hour uses the latest valid hourly field at or before its start. The forecast cycle must precede the first hour by at least three hours. The archive cannot prove what was available in real time. HRRR winds are rotated to geographic axes. Temperature and humidity are interpolated along with wind. Rain stays on the point timeline.

### Wind files with publication checks

For a wind-only tile, use original [NOAA HRRR](https://registry.opendata.aws/noaa-hrrr-pds/) GRIB2 files. Choose an empty folder. The archive script refuses to overwrite an existing file.

```sh
export CLIMATE_FRONT_DIR="$PWD/wind-inputs"
mkdir -p "$CLIMATE_FRONT_DIR"
python -m scripts.archive_front_wind 2024-08-06T00:00:00+00:00 2024-08-06T06:00:00+00:00 39.8103 -121.4358 "$CLIMATE_FRONT_DIR/forecast.npz" --cell 120 --hours 6
```

This example supplies 06 through 11 UTC. Pass the same center, cell size and valid hours with `spatial` enabled. The cycle must be on a UTC hour at least three hours before the start. The reader checks the forecast lead, height, units, grid, vector orientation, paired byte ranges and object modification time by scenario start. It interpolates the original 3 km grid and rotates the vectors to geographic east and north. This provides no additional fine-scale weather detail. Point temperature, humidity and precipitation remain in use. The generated file preserves the object URLs, times and SHA-256 digests of the downloaded wind pairs. Trust only local files you control. The service checks the saved metadata without downloading the source again.

Use `--bucket aws` for the alternate public bucket. A missing file or later modification fails the check. A cloud timestamp establishes evidence about that object only. It cannot prove local delivery. For separate Python workflows, `src.data_ingestion.wind_archive.fire_weather` pairs wind with 2 m temperature in °C. `water_forcing` pairs 2 m temperature with the one-hour precipitation total in mm ending at the requested time. Both require matching version identifiers and publication times.

### Surface layers

Set `mapped_inputs` to true to load selected GeoTIFFs from the same folder. Provide a `surfaces.json` object like `{"dead":"2018-11-08T14:00:00Z"}` and a corresponding `dead.tif`. Use georeferenced files covering the entire tile. Register only layers available by scenario start.

| File stem | Values | Maximum age |
|---|---|---|
| dead | dead fuel moisture, percent | 24 hours |
| live | live fuel moisture, percent | 30 days |
| stress | relative vegetation stress from 0 to 1 | 30 days |
| urban | binary interface mask on burnable land | 3650 days |
| barriers | binary nonburnable mask, takes precedence | 3650 days |

Use `python -m scripts.vegetation_condition current.tif minimum.tif maximum.tif stress.tif` with aligned, quality-masked NDVI and a seasonally matched historical range. The tool masks ranges below 0.05. Stress is a relative index. Measured fuel moisture requires a separate source.

## Water and performance

POST `/api/v1/terrain/basin` with a hazard request, starting soil saturation and snow water equivalent in the environment, basin area in square kilometres, soil capacity in mm and travel time in hours. The hourly balance tracks snow, melt, evaporation, soil storage and routed flow. Rain is uniform and burn severity can reduce infiltration. The channel starts empty by default. The optional basin field `initial_discharge_cms` supplies m³/s and initializes the linear reservoir to release this flow in the first hour without new runoff. This is a decaying initial volume with no continuing baseflow. The API exposes `initial_channel_mm`, the selected `phase`, hourly snowfall and the cumulative `balance_error_mm`. The latter should stay near zero. Use `environment.mixed_precipitation` for the [linear 0–2 °C option](hazards.md). Point hazard screens remain separate from discharge. Use only for scenario comparisons.

Run `python -m scripts.benchmark_front` to compare fixed-rate transport batches with optional CUDA via CuPy. This includes host transfers and checks numerical agreement. The web service uses the Rust extension when available and falls back to NumPy. GPU support covers only the transport kernel. Neither the experimental models nor the independent evaluation check changes deployed defaults.

## Comparing runs

The hourly replay reports the minimum, median and maximum footprint across members alongside first-run diagnostics. These are sample summaries. The range depends on member count and does not measure forecast confidence. Per-hour edge counts and cumulative potential off-grid landings include all members through the selected hour. The top-level clipped flag covers the entire run. Off-grid landings are excluded before evaluating ignition.

Use the soil saturation and starting snow water controls to compare runoff assumptions. The plot reports discharge, peak discharge through the current hour and cumulative routed volume. Rain on snow counts liquid precipitation when snow was present before that hour's melt. The fire simulation uses weather at the start of each interval. The basin uses the precipitation reported at its end. Basin initial conditions do not change the fire forcing.

## Experimental Python interfaces

- Use `fractional_growth(current, cells)` in `src.fire_risk.growth` to distribute a partial final ring equally across tied cells. Supply `before`, `elapsed` and `horizon` together to prioritize previously advancing edges. Times must use the same units. The allocated area is bounded by the current footprint and tile. Keep the floating-point output for area calculations. Casting to a binary mask discards the partial coverage.
- The optional `retain_exceedances=True` in `correct_ensemble` preserves a raw wind or precipitation threshold crossing whenever the corrected estimate drops below that threshold. It can retain false alarms and allow additional crossings. This experiment has no effect on live alerts.
- Rebuild the extension for `advance_ensemble(..., native=True)`. Rayon distributes independent square grids across workers. Set `RAYON_NUM_THREADS` before Python starts to limit concurrency. The benchmark compares Rust, NumPy and available CUDA timings on the same inputs, including conversion costs. It times fixed-rate propagation only.
- Use `latest_version(records, cutoff, max_age=..., processing=...)` in `src.fire_risk.observation_value` on one incident stream of `ObservationVersion` records with unique integer keys. Supply offset-aware observation, publication and optional expiration times. Only versions published by the cutoff minus processing time and still valid at the cutoff qualify. The method returns the newest observation, then the most recent entry, then the largest key, or `None` when no record qualifies. Unknown publication times must be resolved before use.
- `ensemble_readings` combines binary outcomes, per-scenario reading likelihoods and optional scenario weights. `reading_value` returns prior event probability and the variance of conditional probabilities across readings. Include inconclusive readings as a separate category. The variance expresses the expected Brier loss reduction under the supplied distribution. A misspecified distribution can make realized scores worse.

## Historical observation inputs

[Freeze the observation versions for a replay and check both input logs](observation-inputs.md). The helper uses an explicit issue schedule and leaves unavailable observations blank.

## Compare transport on one host

With the matching Rust wheel, CuPy and a CUDA device, run this from the repository root.

```sh
RAYON_NUM_THREADS=4 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  python -m scripts.benchmark_front --suite --interleave --require-native --require-gpu --repeats 12
```

For each synthetic batch size, the benchmark first warms each backend and verifies its output against NumPy. Interleaving rotates the order of NumPy, Rust, vectorized CuPy and fused CUDA across rounds. A multiple of four timed rounds balances the starting method. The reported medians include host conversions, transfers and synchronization. Allocation and validation of the input arrays inside the transport call are timed. Source generation, parity checks and initial kernel compilation are outside the timer. The JSON includes the requested Rayon thread count and every measured duration. Record the CPU, available cores, software versions and GPU alongside the results. Use separate processes when changing thread counts. These timings cannot estimate whole-incident runtime.
