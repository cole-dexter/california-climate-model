# Observatory 4 development preview

The stable workstation still uses the existing solver. The Terrain view adds an optional local scenario. Select the ignition point, choose the scenario controls and step through the hourly overlay. The displayed fraction counts simulated members reaching a cell by that hour. Members vary stochastic spotting only. Identical inputs without spotting give identical runs. Fractions have no calibrated probability interpretation.

## Local front

POST `/api/v1/terrain/front` with the hourly hazard timeline, latitude and longitude. Use the OpenAPI form at `/docs` for request schemas. Supply 1–12 consecutive offset-aware hours with wind speed and direction, temperature, humidity and precipitation. The grid has 65 rows from north to south, each ordered west to east. Set `cell` to 120 or 40 metres and `year` to 2016 or 2025. Finer sampling reduces the domain to 2.6 km across. It cannot resolve features missing from the source. Choose one or five members. Check `clipped`, missing fuel and off-grid ember counts before interpreting extent. History describes the first member. Missing fuel blocks travel.

The level set uses upwind transport, terrain gradients, tabulated fire behavior, evolving moisture and a crown indicator. Weather and moisture are summarized by fuel class for the rate table. Wind varies locally. The optional `feedback` term approximates inflow around recent burning. The `spotting` option samples downwind ignitions at 15-minute intervals, capped at 8 km. Barriers block continuous spread but embers can cross them. Consumption is an exponential proxy. These assumptions cannot resolve building ignition or coupled plume dynamics.

## Optional local files

Point weather and initial moisture of 6% dead and 80% live are defaults. To use gridded files, set `CLIMATE_FRONT_DIR` in the server environment. For example, from the project root with numcodecs installed, prepare one historical tile with

```sh
export CLIMATE_FRONT_DIR="$PWD/front-inputs"
mkdir -p "$CLIMATE_FRONT_DIR"
python -m scripts.archive_hrrr_fields 2018-11-08T12:00:00+00:00 39.8103 -121.4358 "$CLIMATE_FRONT_DIR/forecast.npz"
```

Set `spatial` to true with matching center and resolution. Each hour uses the latest valid hourly field at or before its start. The forecast cycle must precede the first hour by at least three hours. The archive cannot prove what was available in real time. HRRR winds are rotated to geographic axes. Temperature and humidity are interpolated along with wind. Rain stays on the point timeline.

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

POST `/api/v1/terrain/basin` with a hazard request, starting soil saturation and snow water equivalent in the environment, basin area in square kilometres, soil capacity in mm and travel time in hours. The hourly balance tracks snow, melt, evaporation, soil storage and routed flow. Rain is uniform, burn severity can reduce infiltration and the channel starts empty. Point hazard screens remain separate from discharge. Use only for scenario comparisons.

Run `python -m scripts.benchmark_front` to compare fixed-rate transport batches with optional CUDA via CuPy. This includes host transfers and checks numerical agreement. The web service uses the Rust extension when available and falls back to NumPy. GPU support covers only the transport kernel. Neither the experimental models nor the independent evaluation check changes deployed defaults.

## Comparing runs

The hourly replay reports the minimum, median and maximum footprint across members alongside first-run diagnostics. These are sample summaries. The range depends on member count and does not measure forecast confidence. Per-hour edge counts and cumulative potential off-grid landings include all members through the selected hour. The top-level clipped flag covers the entire run. Off-grid landings are excluded before evaluating ignition.

Use the soil saturation and starting snow water controls to compare runoff assumptions. The plot reports discharge, peak discharge through the current hour and cumulative routed volume. Rain on snow counts liquid precipitation when snow was present before that hour's melt. The fire simulation uses weather at the start of each interval. The basin uses the precipitation reported at its end. Basin initial conditions do not change the fire forcing.

## Experimental Python interfaces

- Use `fractional_growth(current, cells)` in `src.fire_risk.growth` to distribute a partial final ring equally across tied cells. Supply `before`, `elapsed` and `horizon` together to prioritize previously advancing edges. Times must use the same units. The allocated area is bounded by the current footprint and tile. Keep the floating-point output for area calculations. Casting to a binary mask discards the partial coverage.
- The optional `retain_exceedances=True` in `correct_ensemble` preserves a raw wind or precipitation threshold crossing whenever the corrected estimate drops below that threshold. It can retain false alarms and allow additional crossings. This experiment has no effect on live alerts.
- Rebuild the extension for `advance_ensemble(..., native=True)`. Rayon distributes independent square grids across workers. Set `RAYON_NUM_THREADS` before Python starts to limit concurrency. The benchmark compares Rust, NumPy and available CUDA timings on the same inputs, including conversion costs. It times fixed-rate propagation only.
