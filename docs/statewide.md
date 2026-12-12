# Statewide hazard layers

The weather map evaluates five indicators at every available grid point for the selected hour. They work in simulations, side-by-side scenarios and live mode. Use the [hourly hazard outlook](hazards.md) for site-specific screening that needs time history or extra inputs. These statewide layers describe weather exposure. They cannot establish ignition probability, fuel condition, actual fire activity or an official warning.

## Data contract

`GET /api/v1/climate/statewide-snapshot?scenario=heat_dome&month=9&hour=2&resolution=0.2&seed=42` gives a simulated frame. Set `live=true` to use the Open-Meteo grid instead. Simulation spacing ranges from 0.2° to 1°. The live grid retains its existing 0.75° spacing. The display interpolates samples between locations, so map colors can obscure local terrain or extremes.

The response keeps the existing status, weather fields, timestamps, resolution and coverage. Each member of `points` adds the following nullable numbers. Temperature values remain in °C at the API boundary. The browser converts display units.

| Field | Interpretation | Limitations |
|---|---|---|
| `fosberg_ffwi` | Instantaneous Fosberg Fire Weather Index, 0–100. Uses equilibrium fuel moisture estimated from temperature and relative humidity, plus near-surface wind. | Distinct from Canadian FWI, which requires moisture history. No observed fuels or rainfall accumulation. |
| `hdw_index` | Surface hot-dry-windy proxy in hPa·m/s. Unrounded vapor pressure deficit in kPa × 10 × wind in m/s. | Uses surface values only. A full atmospheric-column analysis would consider winds and dryness aloft. |
| `heat_exposure_c` | Higher of air temperature and the [NWS shade heat index](https://www.wpc.ncep.noaa.gov/html/heatindex_equation.shtml), matching the hourly heat screen. | Air temperature alone below 26.7 °C or above 50 °C. Direct sunlight, activity, individual vulnerability and acclimatization are outside the model. |
| `wet_bulb_c` | [Stull (2011)](https://doi.org/10.1175/JAMC-D-11-0143.1) wet-bulb approximation from temperature and relative humidity, matching the point diagnostics. | Assumes standard sea-level pressure. RH is floored at 5%. Treat estimates beyond −20 to 50 °C, close to saturation, in very cold and dry weather or at high elevation with caution. |
| `wind_chill_c` | [Wind chill](https://www.weather.gov/safety/cold-wind-chill-chart) using air temperature and sustained wind converted to km/h. | Returns air temperature above 10 °C or below 4.8 km/h, and never returns a warmer value than the air temperature. |

All five fields use the same sampled temperature, relative humidity and wind speed. The existing weather model bounds relative humidity below by 0.5%. Invalid or missing required samples produce no inferred readings. The live provider continues to omit incomplete core weather cells and can return `partial` or `unavailable`. Missing snow or soil moisture does not prevent these screens. An unavailable live grid stays empty.

## Computation and timing

- `hazard_fields` lists the five field names. `hazard_engine` reports `rust-rayon`, `python` or `unavailable`. An empty frame skips the computation.
- `hazard_compute_ms` measures elapsed milliseconds for preparing the batch, evaluating the indicators, transferring native results back to Python and attaching rounded values. Weather generation, external requests, response serialization, HTTP and rendering are outside this timing.
- With the current native wheel installed, PyO3 releases the Python interpreter lock during the calculation. Rayon distributes independent cells in indexed order. Both engines round values in Python at the response boundary. A missing or incompatible extension automatically selects Python. Use `use_rust=false` to explicitly select the Python **hazard** implementation. Installed geography acceleration remains unchanged.
- Simulation requests reuse up to eight static grids of state boundaries, elevations and climate zones per process. Every scenario and hour recomputes its weather. Live weather retains its separate provider cache.

## Checking performance and agreement

From the repository root, install the current extension with `python -m pip install ./rust_core` and run `python -m pytest tests/test_statewide.py`. The native comparison is skipped if the wheel lacks `statewide_hazards`. The tests cover humidity and temperature branch boundaries, invalid readings, clock alignment, coverage and fallback behavior.

This benchmark calls the FastAPI handler directly. It alternates execution order, warms both paths and checks the entire set of map cells for each pair. Run it in the same Python environment as the API.

```python
from statistics import median
from time import perf_counter

from src.api.routes.climate import get_statewide_snapshot
from src.climate.models import ClimateScenario

for resolution in (0.4, 0.2):
    layer_ms = {False: [], True: []}
    route_ms = {False: [], True: []}
    for iteration in range(60):
        pair = {}
        native_first = bool(iteration % 2)
        for native in (native_first, not native_first):
            start = perf_counter()
            frame = get_statewide_snapshot(
                resolution=resolution, scenario=ClimateScenario.HEAT_DOME,
                month=9, hour=2, seed=42, live=False, use_rust=native,
            )
            elapsed = (perf_counter() - start) * 1000
            assert frame["hazard_engine"] == ("rust-rayon" if native else "python")
            pair[native] = frame["points"]
            if iteration >= 5:
                layer_ms[native].append(frame["hazard_compute_ms"])
                route_ms[native].append(elapsed)
        assert pair[True] == pair[False]
    for native in (False, True):
        print(resolution, len(pair[native]), native,
              median(layer_ms[native]), median(route_ms[native]))
```

An illustrative run with Python 3.12, a release build of the statewide module and four Rayon workers on a shared Linux host gave the following medians in milliseconds. Results vary with hardware, CPU contention and grid size. The first native call may initialize the Rayon pool and take longer than Python, especially on the 72-site live grid. Most simulation handler time still goes to weather generation.

| Spacing | Sites | Python layers | Rust layers | Python handler | Rust handler |
|---|---:|---:|---:|---:|---:|
| 0.4° | 263 | 2.32 | 1.24 | 9.95 | 8.94 |
| 0.2° | 1,068 | 10.12 | 4.77 | 48.69 | 44.11 |
