# Reading fire spread grids

Both `POST /api/v1/fire-risk/spread-2d` and `POST /api/v1/fire-risk/monte-carlo` check whether modeled fire reaches the grid edge and expand by default. The 2D route also checks whether the requested ignition points fit. Set `auto_expand` to `false` and leave `adaptive_resolution` off to keep a fixed grid for a controlled comparison. See [experimental physics, adaptive resolution and incremental updates](grid-physics.md) for opt-in 2D settings.

## How expansion works

The default 65 × 65 2D grid has 120 m cells and extends 3.90 km in each cardinal direction. If a burned cell touches the boundary or an extra ignition falls outside, the analytical solver doubles the radius up to 100 cells (201 × 201, 12.06 km from center to side). Each run starts from the same ignition, resolution, weather schedule, moisture and spotting settings. All returned hourly frames come from the last successful run. The default spotting distance cap scales with radius, so expanding a grid can change earlier spread.

The default Monte Carlo grid has 57 × 57 cells at 150 m. Even a single ensemble member touching the edge triggers one rerun at radius 60 (121 × 121 cells, 9.075 km from center to side). A low-probability edge contact can lie outside all three displayed contours. The rerun uses exactly the same seeded weather and moisture draws in the same order. The returned contours, area samples and percentiles all use the final grid. Both solvers can stop the initial analytical run once one member triggers expansion. Mapped runs retain the complete initial result in case the larger tile is unavailable.

For [mapped inputs](landscape.md), the solver requests one wider tile at radius 100 for 2D or 60 for Monte Carlo using the same center, cell size and LANDFIRE year. Both elevation and fuels must cover every cell to use it. Otherwise the solver retains the original tile and reports `landscape_limit`. This includes offline replays without a wider tile. Partial coverage on the initial tile still uses analytical estimates for missing cells. If both layers are unavailable from the outset, the entire run uses analytical estimates and reports `landscape.status = unavailable`.

### Reading the response

- `grid_status.initial_radius_cells`, `final_radius_cells`, `max_radius_cells`, `expanded`, `at_cap` and `auto_expand` describe the grid. A run can finish at the cap while all burned cells fit.
- `initial_boundary_hour` and `first_boundary_hour` give the first output frame touching an edge on the original and returned grids respectively. Monte Carlo reports both hours as null because it aggregates final masks only. For both models, check `initial_boundary_reached` for the original grid and `boundary_reached` for the returned grid. The 2D hourly frames also report edge contact. Treat a footprint that reaches the edge as potentially truncated.
- `stop_reason` records why growth stopped. `contained` means the footprint and input locations fit inside the grid. It says nothing about firefighting containment. `disabled`, `radius_cap` and `landscape_limit` identify unresolved limits.
- `ignitions_used` includes the primary start. `ignitions_outside_grid`, `ignitions_duplicate` and `ignitions_nonburnable` count rejected starts on the returned grid. `treated_cells` counts newly nonburnable cells.

## Observation and treatment scenarios

This illustrative 2D request starts two fires at the same instant and removes burnable fuel from a circular patch.

```json
{
  "ignition_latitude": 34.235,
  "ignition_longitude": -118.701,
  "time_hours": 4,
  "additional_ignitions": [{"latitude": 34.225, "longitude": -118.720}],
  "fuel_breaks": [{"latitude": 34.217, "longitude": -118.713, "radius_m": 250}]
}
```

Supply up to 128 additional locations from one time slice. Each maps to the nearest cell. The Python and native solvers propagate all starts in one time-ordered queue. They count overlapping areas once and share a spotting budget. Native multiple starts require ca-climate-core 0.3.0 or later. With an older core, multiple starts use Python. A satellite heat detection can be displaced from burning ground. Check its acquisition time, confidence and source before including it. Never evaluate a prediction against the same detections used to initialize it.

Up to 32 circles of radius greater than zero and at most 5,000 m mark cells whose centers fall within the circle as nonburnable for that run. Sub-cell patches may affect no cells. This idealized scenario assumes complete fuel removal. Real treatments and prior burns can retain fuels, and modeled embers may cross a break.

## Regression checks

Both analytical replays below use their bundled hourly weather, 5.5% moisture, spotting enabled and 120 m cells. These are model outputs over the first 11 hours.

| Replay | First edge contact | Fixed 65 × 65 acres | Expanded acres | Returned grid | Final edge contact |
|---|---:|---:|---:|---|---|
| Camp 2018 | Hour 11 | 2,145.67 | 2,159.90 | 129 × 129 | None |
| Woolsey 2018 | Hour 4 | 1,679.53 | 3,942.62 | 201 × 201 | None |

A separate live-service check with USGS 3DEP and 2016 LANDFIRE returned full coverage on both expanded 201 × 201 grids. At hour 11 those runs produced 11,884.78 acres for Camp and 5,661.28 for Woolsey, with neither footprint touching the final boundary. These figures depend on service availability and raster revisions. Cold exports needed a retry with `LIVE_DATA_TIMEOUT_SECONDS=45` during testing.

Expansion removes substantial truncation at Woolsey. At Camp, the noon footprint stays at 967.86 acres with either grid. [NIST’s Camp Fire reconstruction](https://nvlpubs.nist.gov/nistpubs/TechnicalNotes/NIST.TN.2135.pdf#page=19) places spot fires about 12 km from ignition by 07:50 Pacific. The analytical simulation reaches only about 2.12 km by 08:00. A grid that fits the modeled footprint can still miss early long-range spread. Final incident perimeters represent a different time horizon and cannot establish hourly accuracy. Use these comparisons for research and education only.

Run `python -m pytest tests/test_grid_expansion.py tests/test_spread_masks.py tests/test_landscape.py` to reproduce the regression checks offline.
