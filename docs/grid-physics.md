# Experimental fire spread options

The deterministic 2D solver and `POST /api/v1/fire-risk/spread-2d` support five independent switches. All are off by default. These are scenario experiments. There is no demonstrated gain in forecast accuracy, and the results are unsuitable for operational decisions. The Monte Carlo solver retains its existing physics.

## Reading the scenarios

- `dynamic_moisture` starts with the supplied dead fuel percentage and the scalar model’s default live fuel estimate (September, 21 days since rain, 63.5%). Each hour the previous interval’s temperature, humidity and precipitation set a one-hour dead fuel target through the existing moisture suite. Dead fuel relaxes toward that target with a one-hour time constant. Live fuel approaches a wetness proxy of 50 plus three times the target, capped at 130%, with a 120-hour time constant. Both updates use exponential relaxation. An explicit scheduled dead fuel value resets that hour’s state. The model uses the same moisture state throughout the domain. It has no soil-water or species observations. See `physics.moisture_history` for hour-start percentages.
- `terrain_wind` projects the elevation gradient onto the direction of travel and across it. A 12% increase in along-wind grade adds one wind speed step. The five factors range from 0.70 to 1.30 in steps of 0.15. A cross-slope over 10% turns the flow 10° toward the lower side. Calm winds stay calm. Hourly local wind drives the fuel-specific spread, flame and spotting calculations, alongside the existing slope correction. `physics.wind_speed_factor_min` and `wind_speed_factor_max` cover the whole grid. Smooth analytical terrain can yield a factor of one everywhere. This heuristic lacks measured wind fields and may double count slope effects.
- `physical_spotting` requires `enable_spotting`. It preserves the scalar model’s spotting eligibility and head-rate boost. For an eligible source above 1,500 kW/m, a transport speed of 80% of local wind and an assumed residence time of 45 times the square root of flame length in meters (up to 300 seconds) give a flight envelope. Fuel propensity and the scalar model’s dead-fuel dryness factor scale this distance. The greater of that estimate and the original scalar distance is capped at 5 km. Envelopes of at least 100 m launch three deterministic candidates at 72%, 100% and 78% distance, at −10°, 0° and +10°. Each takes its own flight time plus a seven-minute delay. The model permits one fan per hour and stops launching fans once at least 12 candidates have improved arrival times. A spot can later be overtaken. The distances in `spot_fires` are intended travel distances before cell snapping. Nonburnable targets reject embers. Off-grid candidates count toward `physics.spots_outside_grid` and trigger an edge warning and optional expansion. Their distances never shrink to fit the grid. The 5 km cap still excludes some observed long-distance firebrands.

The wind and flight coefficients have not been calibrated. The existing graph assigns an edge travel time using conditions at departure. Updating the weather does not recompute an edge already in transit. The Python and Rust kernels use the same experimental rate tables. Native wind fields, physical spotting and continuation require core 0.4.0. Python handles these requests if the installed extension lacks support.

## Grid size and repeated runs

`adaptive_resolution` allows one global change of spacing after a pilot solve and ordinary [grid expansion](grid-accuracy.md). A contained fire within 75% of the radius can use a finer lattice if the radius is at most 50 cells and spacing is at least 60 m. The grid keeps the same geographic footprint. Resolution triples where the 201-cell dimension and 30 m spacing limits allow it. Otherwise the radius doubles. If auto-expansion is enabled and the fire reaches the radius cap, spacing can instead double once, up to 1,000 m. The solver recomputes all frames on the final lattice. It never interpolates a burned perimeter. One more resolution change is not attempted even if the updated result still clips.

Mapped runs require complete new elevation and fuel layers. Missing coverage preserves the last usable tile. The bundled 120 m and 40 m replay tiles cover the same 7.8 km square. Resampling can change the ignition fuel, remove a narrow barrier, or expose a new one. Inspect `grid_status.resolution_change`, `initial_cell_size_m`, the final `cell_size_m`, `ignitions_used` and `boundary_reached`. An increase in physical extent sets `expanded`. To hold the domain and resolution fixed, turn off both `adaptive_resolution` and `auto_expand`.

`incremental` caches up to eight prepared terrains and eight arrival snapshots per worker in memory. A longer request with the same engine, grid, fuels, starts, treatments, spotting and rate history can continue from tentative arrivals at the previous horizon. A changed history, shorter horizon, new lattice or a deferred ember landing forces a fresh solve. Changing only future forcing preserves reuse. Identical requests can reuse a finished solve. Every response still reconstructs polygons and hourly frames. `grid_status.reused_cells` includes cached terrain cells across all pilot and final solves. `resumed_from_hour` reports reuse on the final grid, or null. The cache is shared across requests in one worker and is lost at restart.

## Reproduce offline

Run from the repository root with dependencies installed. The script uses bundled weather and archived USGS 3DEP and LANDFIRE 2016 inputs. It verifies equality of frames, spot lists and arrival samples for incremental versus fresh runs and adaptive versus direct fine runs.

```sh
PYTHONPATH=. RAYON_NUM_THREADS=4 python scripts/benchmark_grid_physics.py --repeats 5
PYTHONPATH=. python scripts/benchmark_grid_physics.py --python --repeats 5
python -m pytest tests/test_grid_physics.py tests/test_grid_expansion.py
```

The three physics switches together changed modeled acres in both directions. These paired runs use 120 m cells, 5.5% initial dead fuel moisture and fixed domains. The analytical domain is 201 × 201 and mapped runs use 65 × 65. Each pair uses the same input weather and time horizon.

| Replay | Analytical hours | Default acres | Experimental acres | Mapped default at 2 h | Mapped experimental at 2 h |
|---|---:|---:|---:|---:|---:|
| Camp | 11 | 2,159.90 | 2,658.06 | 526.63 | 491.05 |
| Woolsey | 11 | 3,942.62 | 8,461.68* | 338.04 | 455.46 |
| August Complex | 7 | 138.77 | 185.03 | 64.05 | 88.96 |

\* The experimental Woolsey footprint reached the analytical grid edge in hour 7. The reported 11-hour area may be truncated. None of the other runs above reached an edge. This comparison measures sensitivity only. A final incident perimeter cannot establish accuracy at these early horizons.

On one Linux host with four Rayon threads, the median complete solve times in milliseconds over five trials were as follows. Each trial cleared the terrain and arrival caches. Timings exclude loading the archived input files.

| Camp scenario | Python | Rust 0.4.0 |
|---|---:|---:|
| Five fresh requests at hours 4, 6, 8, 10 and 11 | 2,151.60 | 75.40 |
| Same sequence with incremental updates | 540.65 | 49.34 |
| Mapped hour 1, fixed 120 m | 2.76 | 0.85 |
| Mapped hour 1, pilot plus 40 m refinement | 15.85 | 3.57 |

The finer run changed hour-one acreage from 131.66 to 70.38 and took more time. Reuse depends on request order, available cache entries, hardware and workload.
