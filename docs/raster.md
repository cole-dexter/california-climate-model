# Native terrain and fuel rasters

The Rust extension reads classified LANDFIRE fuels and fills missing terrain cells before a spread run. Python and Rasterio still fetch, validate, resample and reproject the original raster bands. Existing LANDFIRE vintages, elevation limits, north-up orientation and archived geographic bounds are unchanged. Install the current extension using `python -m pip install ./rust_core` from the project root with a Rust toolchain available. An older extension keeps the previous list transport. Without an extension the model uses NumPy classification and the Python terrain path.

The two Rust helpers operate on C-order arrays serialized with native byte order.

- `classify_fuels` accepts float64 FBFM40 codes and a 256-byte lookup built from the same Python fuel families as the NumPy fallback. Only exact integer codes in range may match. Unknown codes remain missing. Existing nonburnable classes remain barriers.
- `prepare_raster` accepts latitude and longitude axes, float64 elevations, and one unsigned byte per spread fuel ID. IDs 0–5 use spread-table order, 6 marks a barrier and 255 marks missing fuel. A nonfinite DEM cell receives an analytical elevation. A missing fuel class receives the geographic estimate using the resolved elevation. A measured elevation of zero remains zero, even where the established geographic classifier uses an analytical elevation to choose the climate zone. The Rust function checks axis lengths, class IDs and byte counts before processing a grid of at most 201 × 201 cells.

Coverage metadata describes the original bands before filling. Rust produces fresh buffers for each call, so fuel break scenarios cannot alter a previous run or the source rasters. Additional ignitions use the same prepared field. The simulation expands onto mapped terrain only when the additional area has complete coverage. Input changes must be evaluated separately from improvements in computational speed.

## Reproduce the checks

Run the following from the repository root.

```sh
cargo test --locked --manifest-path rust_core/Cargo.toml
LANDSCAPE_OFFLINE=1 python -m pytest -q tests/test_raster.py tests/test_landscape.py tests/test_grid_expansion.py tests/test_spread_masks.py
```

This microbenchmark times the full preparation of one synthetic 201 × 201 tile. It excludes network, reprojection, spread propagation and GeoJSON export. The Python preparation loop can still call an installed scalar elevation kernel. Per-machine timings vary. Test equality before comparing timings.

```sh
python - <<'PY'
from statistics import median
from timeit import repeat
import numpy as np
from src.climate.models import GeographicPoint
from src.data_ingestion.landscape import LandscapeGrid
from src.fire_risk import grid_spread as grid

assert hasattr(grid._rust_core, "prepare_raster")
point = GeographicPoint(37, -120, 555)
rng = np.random.default_rng(2)
z = rng.uniform(-86, 4410, (201, 201))
v = rng.choice(list(grid._FUEL_IDS), z.shape).astype(object)
tile = LandscapeGrid(z, v, {})

def prepare(native):
    return grid._prepare_grid(point, 100, 120, native, tile)

for case in ("complete", "partial"):
    if case == "partial":
        z[::2, :] = np.nan
        v[:, ::2] = None
    reference, result = prepare(False), prepare(True)
    np.testing.assert_allclose(reference.elevation, result.elevation, rtol=0, atol=1e-9)
    np.testing.assert_array_equal(reference.vegetation, result.vegetation)
    for native in (False, True):
        ms = median(repeat(lambda: prepare(native), repeat=7, number=3)) * 1000 / 3
        print(case, "Rust" if native else "Python", round(ms, 3), "ms")
PY
```
