//! Raster packing and missing-cell interpolation on the solver's north-up grid.
//! The wire format is C-order native-endian float64 heights and one byte per fuel.
//! Python owns the LANDFIRE class table. No raster or geospatial I/O occurs here.

use super::{determine_vegetation_id, estimate_elevation_core, NONBURNABLE};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};

const MISSING: u8 = 255;
const MAX_SIDE: usize = 201;

fn valid_class(id: u8) -> bool {
    id == MISSING || usize::from(id) <= NONBURNABLE
}

#[inline]
fn classify(code: f64, table: &[u8]) -> u8 {
    // Unknown, fractional and non-finite codes are missing, never barriers.
    if (0.0..256.0).contains(&code) && code.fract() == 0.0 {
        table[code as usize]
    } else {
        MISSING
    }
}

/// Convert native-endian FBFM40 f64 bytes to uint8 solver fuel classes.
#[pyfunction]
fn classify_fuels<'py>(
    py: Python<'py>,
    codes: &[u8],
    lookup: &[u8],
) -> PyResult<Bound<'py, PyBytes>> {
    if codes.len() % 8 != 0 || codes.len() > MAX_SIDE * MAX_SIDE * 8 {
        return Err(PyValueError::new_err("Invalid fuel raster length"));
    }
    if lookup.len() != 256 || !lookup.iter().copied().all(valid_class) {
        return Err(PyValueError::new_err("Invalid fuel lookup table"));
    }
    let ids = py.allow_threads(|| {
        codes
            .chunks_exact(8)
            .map(|bytes| classify(f64::from_ne_bytes(bytes.try_into().unwrap()), lookup))
            .collect::<Vec<u8>>()
    });
    Ok(PyBytes::new(py, &ids))
}

fn resolve(lat: f64, lon: f64, elevation: f64, id: u8) -> (f64, u8) {
    let z = if elevation.is_finite() {
        elevation
    } else {
        estimate_elevation_core(lat, lon)
    };
    let fuel = if id == MISSING {
        // CaliforniaGeography uses elevation == 0 as the default for its zone
        // lookup. Match it without changing a measured sea-level DEM cell.
        let zone_elevation = if z == 0.0 {
            estimate_elevation_core(lat, lon)
        } else {
            z
        };
        determine_vegetation_id(lat, lon, zone_elevation) as u8
    } else {
        id
    };
    (z, fuel)
}

/// Fill holes independently so partial DEM and fuel coverage are retained.
#[pyfunction]
fn prepare_raster<'py>(
    py: Python<'py>,
    latitudes: Vec<f64>,
    longitudes: Vec<f64>,
    elevation: &[u8],
    fuels: &[u8],
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    let n = latitudes.len();
    if !(3..=MAX_SIDE).contains(&n)
        || n % 2 == 0
        || longitudes.len() != n
        || latitudes.iter().chain(&longitudes).any(|v| !v.is_finite())
        || elevation.len() != n * n * 8
        || fuels.len() != n * n
        || !fuels.iter().copied().all(valid_class)
    {
        return Err(PyValueError::new_err(
            "Invalid raster dimensions, coordinates or fuel classes",
        ));
    }
    let (mut heights, mut ids) = (elevation.to_vec(), fuels.to_vec());
    py.allow_threads(|| {
        for (i, (bytes, id)) in heights.chunks_exact_mut(8).zip(&mut ids).enumerate() {
            let z = f64::from_ne_bytes((&*bytes).try_into().unwrap());
            if z.is_finite() && *id != MISSING {
                continue;
            }
            let (height, fuel) = resolve(latitudes[i / n], longitudes[i % n], z, *id);
            bytes.copy_from_slice(&height.to_ne_bytes());
            *id = fuel;
        }
    });
    Ok((PyBytes::new(py, &heights), PyBytes::new(py, &ids)))
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(classify_fuels, m)?)?;
    m.add_function(wrap_pyfunction!(prepare_raster, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes_are_not_rounded_or_wrapped() {
        let mut lookup = [MISSING; 256];
        lookup[91] = NONBURNABLE as u8;
        lookup[102] = 1;
        assert_eq!(classify(91.0, &lookup), NONBURNABLE as u8);
        assert_eq!(classify(102.0, &lookup), 1);
        for code in [-91.0, 91.1, 102.5, 358.0, f64::NAN, f64::INFINITY] {
            assert_eq!(classify(code, &lookup), MISSING);
        }
    }

    #[test]
    fn partial_measurements_have_priority() {
        let z = estimate_elevation_core(37.0, -118.0);
        assert_eq!(resolve(37.0, -118.0, f64::NAN, 6), (z, 6));
        assert_eq!(
            resolve(37.0, -118.0, 0.0, MISSING),
            (0.0, determine_vegetation_id(37.0, -118.0, z) as u8)
        );
        assert_eq!(resolve(37.0, -118.0, -50.0, MISSING), (-50.0, 5));
    }
}
