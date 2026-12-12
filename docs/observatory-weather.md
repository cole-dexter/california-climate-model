# Observatory weather and fire indices

The observatory separates scenario output, current forecasts, and historical reconstructions. Time labels use Pacific time with explicit UTC offsets. Fire indices and the `critical_fire_weather` threshold are model outputs. Check active National Weather Service alerts separately.

## Compare the same hour

Pass the same `month`, `seed`, and `scenario` to each simulated view. These requests compare the weather 14 hours into a January Santa Ana scenario.

```sh
curl 'http://localhost:8000/api/v1/climate/timeline/34.14/-118.80?scenario=santa_ana&month=1&seed=117&days_since_rain=60'
curl 'http://localhost:8000/api/v1/climate/statewide-snapshot?scenario=santa_ana&month=1&seed=117&hour=14'
curl 'http://localhost:8000/api/v1/climate/compare-scenarios/34.14/-118.80?month=1&seed=117&hour=14&days_since_rain=60&all_scenarios=true'
```

- The timeline contains 25 samples from hour 0 through hour 24. Compare `timeline[14]` with the matching row in `comparisons`. The map interpolates conditions between sampled sites. Exact values match at common coordinates.
- Selecting a month starts the simulation at 3 pm on day 15 of a fixed non-leap reference year (2025). The SSP scenarios change weather parameters on that common clock. The reference year is independent of the projection horizon. Without a month, the map, point timeline, comparison and FWI routes use 3 pm today in California. Diagnostic and forecast routes retain their current-time defaults unless passed a month.
- `seed` defaults to 42. The forecast and both sides of the comparison share a regional AR(1) weather sequence. Wind direction varies smoothly around each zone’s prevailing direction using correlated random perturbations. Their scale is heuristic. This model supports scenario comparisons. Local operational wind predictions require independent validation.
- The standard scenario grid defaults to 0.5° spacing. Set `resolution` between 0.2° and 1°. The point timeline and comparison start with 35 dry days by default. Wind is measured in m/s from the stated direction in degrees clockwise from north.
- The scenario timeline estimates hourly fire weather from available rainfall over the preceding 24 hours, including the selected hour. Initial moisture codes use the dry-day estimate. At hour 24 the model advances the codes from hour 0. These estimates depend on the initial conditions and incomplete pre-run precipitation history.

## Live forecasts

Use `GET /api/v1/climate/statewide-snapshot?live=true&hour=6` for the statewide forecast six hours ahead. Hour 0 is the current full hour. Each frame carries a valid time, provider and retrieval timestamp. The grid uses a single batched [Open-Meteo forecast request](https://open-meteo.com/en/docs) per UTC hour per process for all 25 frames. The default California mask samples 72 locations at 0.75° spacing. This coarser sampling limits upstream requests. Failed requests have a one-minute retry interval.

The live grid includes snow depth in meters and volumetric soil moisture in the top centimeter (m³/m³). Missing values are null. Incomplete weather coverage returns `partial`, and a failed fetch returns `unavailable` with an empty grid. Snow depth represents modeled snow cover and does not measure snow water equivalent. Display [Open-Meteo attribution](https://open-meteo.com/en/terms) with map products.

Use `GET /api/v1/live/point-weather/{lat}/{lon}` for the current location, 24-hour forecast timeline, and seven-day outlook. The current weather and hour-zero fire indices use the same provider sample. The point estimate can differ from an interpolation between grid locations. The matching `/api/v1/climate/timeline/{lat}/{lon}?live=true` view returns an empty timeline if the provider fails.

## Replays

`GET /api/v1/climate/replays/{event_id}` provides the event-specific weather sequence, ignition site and local timestamps. These series reconstruct conditions for an event. The model computes fire behavior for each weather sample using an analytical terrain slope and the event’s fuel class. An observed final boundary from the landscape service describes a different time horizon from any hourly simulated perimeter.
