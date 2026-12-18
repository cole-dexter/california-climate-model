//! High-performance Rust compute kernel for California Climate Model.
//!
//! Accelerates:
//! 1. Analytical California DEM (`estimate_elevation`, `estimate_elevation_grid`)
//! 2. California state boundary ray-casting (`is_in_california`, `is_in_california_grid`)
//! 3. 16-direction anisotropic 2D terrain-aware Dijkstra Rothermel fire spread,
//!    downwind Albini (1979) ember-spotting jumps, and arrival grids for hourly isochrones
//! 4. Rayon-parallelized (zero-GIL) Monte Carlo wildfire burn-probability ensembles

use pyo3::prelude::*;
use pyo3::pybacked::PyBackedBytes;
use pyo3::types::{PyBytes, PyDict};
use std::sync::atomic::{AtomicBool, Ordering as AtomicOrdering};
mod discovery;
mod embers;
mod front;
mod history;
mod raster;
mod statewide;
use rayon::prelude::*;
use std::cmp::Ordering;
use std::collections::BinaryHeap;
use std::f64::consts::SQRT_2;

const METERS_PER_DEG_LAT: f64 = 111_320.0;
const NONBURNABLE: usize = 6;
const MAX_IGNITIONS: usize = 129;
const MAX_ENSEMBLE_MEMBERS: usize = 1024;
const SQRT_5: f64 = 2.23606797749979;

/// Simplified California state boundary polygon (lat, lon).
const CALIFORNIA_BOUNDARY: [(f64, f64); 24] = [
    (42.00, -124.21),
    (41.75, -124.20),
    (40.80, -124.16),
    (40.44, -124.41),
    (39.45, -123.81),
    (38.95, -123.73),
    (38.00, -123.02),
    (37.77, -122.51),
    (36.97, -122.03),
    (36.60, -121.90),
    (35.65, -121.28),
    (34.45, -120.47),
    (34.02, -118.50),
    (33.46, -117.70),
    (32.53, -117.12),
    (32.72, -114.72),
    (33.60, -114.53),
    (34.84, -114.61),
    (35.00, -114.63),
    (36.00, -115.65),
    (37.00, -116.95),
    (38.00, -118.25),
    (39.00, -120.00),
    (42.00, -120.00),
];

/// Piecewise-linear approximation of California's Pacific coastline longitude.
const COAST_PTS: [(f64, f64); 8] = [
    (32.5, -117.12),
    (34.0, -118.50),
    (34.45, -120.47),
    (36.6, -121.90),
    (37.8, -122.51),
    (39.5, -123.81),
    (40.44, -124.41),
    (42.0, -124.21),
];

/// 16-connected anisotropic neighbor offsets: (drow, dcol, dist_multiplier, bearing_deg)
/// Includes 8 cardinal/diagonal moves plus 8 knight's moves (22.5-deg angular resolution)
/// to eliminate octagonal grid distortion on elongated wind-driven fires.
const NEIGHBORS_16: [(isize, isize, f64, f64); 16] = [
    (-1, 0, 1.0, 0.0),            // N
    (-2, 1, SQRT_5, 26.565051),   // NNE
    (-1, 1, SQRT_2, 45.0),        // NE
    (-1, 2, SQRT_5, 63.434949),   // ENE
    (0, 1, 1.0, 90.0),            // E
    (1, 2, SQRT_5, 116.565051),   // ESE
    (1, 1, SQRT_2, 135.0),        // SE
    (2, 1, SQRT_5, 153.434949),   // SSE
    (1, 0, 1.0, 180.0),           // S
    (2, -1, SQRT_5, 206.565051),  // SSW
    (1, -1, SQRT_2, 225.0),       // SW
    (1, -2, SQRT_5, 243.434949),  // WSW
    (0, -1, 1.0, 270.0),          // W
    (-1, -2, SQRT_5, 296.565051), // WNW
    (-1, -1, SQRT_2, 315.0),      // NW
    (-2, -1, SQRT_5, 333.434949), // NNW
];

#[inline]
fn approx_coast_longitude(latitude: f64) -> f64 {
    if latitude <= COAST_PTS[0].0 {
        return COAST_PTS[0].1;
    }
    if latitude >= COAST_PTS[COAST_PTS.len() - 1].0 {
        return COAST_PTS[COAST_PTS.len() - 1].1;
    }
    for w in COAST_PTS.windows(2) {
        let (lat0, lon0) = w[0];
        let (lat1, lon1) = w[1];
        if lat0 <= latitude && latitude <= lat1 {
            let t = (latitude - lat0) / (lat1 - lat0);
            return lon0 + t * (lon1 - lon0);
        }
    }
    -122.0
}

#[inline]
fn is_in_california_core(latitude: f64, longitude: f64) -> bool {
    let n = CALIFORNIA_BOUNDARY.len();
    let mut inside = false;
    let mut j = n - 1;
    for i in 0..n {
        let (yi, xi) = CALIFORNIA_BOUNDARY[i];
        let (yj, xj) = CALIFORNIA_BOUNDARY[j];
        let intersects = ((yi > latitude) != (yj > latitude))
            && (longitude < (xj - xi) * (latitude - yi) / ((yj - yi) + 1e-12) + xi);
        if intersects {
            inside = !inside;
        }
        j = i;
    }
    inside
}

#[inline]
fn estimate_elevation_core(latitude: f64, longitude: f64) -> f64 {
    let coast_lon = approx_coast_longitude(latitude);
    let dist_from_coast_deg = (longitude - coast_lon).max(0.0);

    let mut elev = 15.0 + 120.0 * dist_from_coast_deg.min(0.4);

    if (34.5..=41.8).contains(&latitude) {
        let coast_ridge_dist = dist_from_coast_deg - 0.35;
        let coast_ridge = 780.0 * (-(coast_ridge_dist / 0.28).powi(2)).exp();
        let bay_gap = 1.0 - 0.72 * (-((latitude - 37.85) / 0.32).powi(2)).exp();
        elev += coast_ridge * bay_gap;
    }

    if (34.8..=40.7).contains(&latitude) {
        let cv_center_lon = -119.0 - (latitude - 35.0) * (3.3 / 5.5);
        let cv_dist = (longitude - cv_center_lon).abs();
        let cv_mask = (-(cv_dist / 0.55).powi(2)).exp();
        let valley_floor = 25.0 + 18.0 * (latitude - 38.0).abs();
        elev = elev * (1.0 - 0.88 * cv_mask) + valley_floor * (0.88 * cv_mask);
    }

    if (35.2..=40.8).contains(&latitude) {
        let sierra_crest_lon = -118.00 - (latitude - 36.0) * (2.2 / 4.3);
        let sierra_dist = longitude - sierra_crest_lon;
        let sigma = if sierra_dist < 0.0 { 0.62 } else { 0.30 };
        let peak_height = 2200.0 + 1650.0 * (-((latitude - 36.6) / 1.4).powi(2)).exp();
        let sierra = peak_height * (-(sierra_dist / sigma).powi(2)).exp();
        elev += sierra;
    }

    if latitude >= 39.8 {
        let shasta_d2 = ((latitude - 41.41) / 0.45).powi(2) + ((longitude + 122.19) / 0.55).powi(2);
        let lassen_d2 = ((latitude - 40.49) / 0.45).powi(2) + ((longitude + 121.50) / 0.55).powi(2);
        let klamath_d2 =
            ((latitude - 41.20) / 0.85).powi(2) + ((longitude + 123.10) / 0.70).powi(2);
        elev += 2600.0 * (-shasta_d2).exp()
            + 1900.0 * (-lassen_d2).exp()
            + 1250.0 * (-klamath_d2).exp();
    }

    let san_bernardino_d2 =
        ((latitude - 34.18) / 0.32).powi(2) + ((longitude + 117.0) / 0.75).powi(2);
    let san_jacinto_d2 = ((latitude - 33.75) / 0.35).powi(2) + ((longitude + 116.7) / 0.40).powi(2);
    let laguna_d2 = ((latitude - 32.95) / 0.45).powi(2) + ((longitude + 116.5) / 0.30).powi(2);
    elev += 2100.0 * (-san_bernardino_d2).exp()
        + 1650.0 * (-san_jacinto_d2).exp()
        + 1100.0 * (-laguna_d2).exp();

    if longitude > -118.2 && (34.2..=37.5).contains(&latitude) {
        let mojave_blend = 1.0 / (1.0 + (-(longitude + 117.5) * 4.0).exp());
        elev = elev.max(720.0 * mojave_blend);
    }
    if latitude > 40.5 && longitude > -121.2 {
        elev = elev.max(1350.0);
    }

    let dv_d2 = ((latitude - 36.25) / 0.35).powi(2) + ((longitude + 116.82) / 0.22).powi(2);
    let salton_d2 = ((latitude - 33.30) / 0.40).powi(2) + ((longitude + 115.85) / 0.30).powi(2);
    elev -= 920.0 * (-dv_d2).exp();
    elev -= 800.0 * (-salton_d2).exp();

    elev.clamp(-86.0, 4421.0)
}

#[inline]
fn determine_vegetation_id(latitude: f64, longitude: f64, elev: f64) -> usize {
    let coast_lon = approx_coast_longitude(latitude);
    let dist_from_coast = longitude - coast_lon;

    let zone: u8 = if latitude >= 40.3 && dist_from_coast > 0.55 {
        6
    } else if (35.3..=40.4).contains(&latitude)
        && elev >= 950.0
        && (-121.0..=-117.6).contains(&longitude)
    {
        5
    } else if (latitude < 37.6 && longitude > -117.5 && elev < 1600.0)
        || (latitude < 34.0 && longitude > -116.4)
    {
        7
    } else if dist_from_coast <= 0.70 {
        if latitude >= 38.6 {
            0
        } else if latitude >= 34.45 {
            1
        } else {
            2
        }
    } else if latitude < 34.6 && longitude <= -116.4 {
        2
    } else if (34.8..=40.5).contains(&latitude) && elev < 600.0 {
        if latitude >= 38.0 {
            3
        } else {
            4
        }
    } else if elev >= 1100.0 {
        if latitude < 40.3 {
            5
        } else {
            6
        }
    } else {
        4
    };

    match zone {
        5 | 6 => {
            if elev >= 1200.0 {
                2
            } else {
                3
            }
        }
        0 => 2,
        7 => 4,
        3 | 4 => {
            if elev < 180.0 {
                5
            } else {
                1
            }
        }
        2 => 0,
        1 => {
            if elev >= 350.0 {
                0
            } else {
                3
            }
        }
        _ => 1,
    }
}

#[derive(Copy, Clone, Debug)]
struct SpreadParams {
    r_head: f64,
    directional_rates: [f64; 16],
    bearing: f64,
    intensity: f64,
    flame: f64,
    spotting_m: f64,
}

#[derive(Copy, Clone, Debug)]
struct SpotFireEvent {
    src_lat: f64,
    src_lon: f64,
    dst_lat: f64,
    dst_lon: f64,
    arrival_hours: f64,
    distance_m: f64,
}

#[derive(Copy, Clone, PartialEq)]
struct HeapNode {
    time: f64,
    idx: usize,
}

impl Eq for HeapNode {}

impl Ord for HeapNode {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .time
            .partial_cmp(&self.time)
            .unwrap_or(Ordering::Equal)
            // Match Python heapq tie-breaking (smallest row, then column).
            .then_with(|| other.idx.cmp(&self.idx))
    }
}

impl PartialOrd for HeapNode {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

struct TerrainGrid {
    n: usize,
    center: usize,
    lat: Vec<f64>,
    lon: Vec<f64>,
    elev: Vec<f64>,
    veg: Vec<usize>,
}

impl TerrainGrid {
    fn build(
        ig_lat: f64,
        ig_lon: f64,
        cell_size_m: f64,
        radius: usize,
        landscape: Option<Landscape>,
    ) -> PyResult<Self> {
        if radius == 0
            || radius > 100
            || !ig_lat.is_finite()
            || !ig_lon.is_finite()
            || !cell_size_m.is_finite()
            || cell_size_m <= 0.0
        {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "Invalid grid dimensions",
            ));
        }
        let n = 2 * radius + 1;
        let total = n * n;
        let lon_scale = ig_lat.to_radians().cos().max(0.1);
        let dlat = cell_size_m / METERS_PER_DEG_LAT;
        let lat: Vec<_> = (0..n)
            .map(|r| ig_lat - (r as f64 - radius as f64) * dlat)
            .collect();
        let lon: Vec<_> = (0..n)
            .map(|c| ig_lon + (c as f64 - radius as f64) * dlat / lon_scale)
            .collect();
        let supplied = landscape.is_some();
        let (mut elev, mut veg) = match landscape {
            Some(Landscape::Packed((heights, fuels))) => {
                if heights.len() != total * 8 || fuels.len() != total {
                    return Err(pyo3::exceptions::PyValueError::new_err(
                        "Invalid packed landscape dimensions",
                    ));
                }
                let z = heights
                    .chunks_exact(8)
                    .map(|b| f64::from_ne_bytes(b.try_into().unwrap()))
                    .collect();
                (z, fuels.iter().map(|&id| usize::from(id)).collect())
            }
            Some(Landscape::Lists(arrays)) => arrays,
            None => (vec![0.0; total], vec![0usize; total]),
        };
        if elev.len() != total
            || veg.len() != total
            || veg.iter().any(|&v| v > NONBURNABLE)
            || elev.iter().any(|z| !z.is_finite())
        {
            return Err(pyo3::exceptions::PyValueError::new_err(
                "Invalid landscape grid",
            ));
        }

        if !supplied {
            elev.par_chunks_mut(n)
                .zip(veg.par_chunks_mut(n))
                .enumerate()
                .for_each(|(r, (heights, fuels))| {
                    for (c, &x) in lon.iter().enumerate() {
                        heights[c] = estimate_elevation_core(lat[r], x);
                        fuels[c] = determine_vegetation_id(lat[r], x, heights[c]);
                    }
                });
        }

        Ok(Self {
            n,
            center: radius,
            lat,
            lon,
            elev,
            veg,
        })
    }
}

// The Python wrapper verifies unchanged terrain, starts and weather/rates
// before providing an immutable arrival buffer including tentative times.
type Frontier = (PyBackedBytes, f64, isize, usize);

#[derive(Default)]
struct RunOptions<'a> {
    wind_classes: Option<(usize, &'a [u8])>,
    transport: Option<&'a [f64]>,
    save_frontier: bool,
    resume: Option<(&'a [u8], f64, isize, usize)>,
}

struct RunStatus {
    last_spot_hour: isize,
    outside_count: usize,
    first_outside: f64,
    can_resume: bool,
}

/// 16-connected anisotropic Dijkstra spread with optional downwind ember jumps.
fn run_dijkstra_core(
    grid: &TerrainGrid,
    cell_size_m: f64,
    max_time_s: f64,
    params_by_hour_veg: &[SpreadParams],
    starts: &[(usize, usize)],
    enable_spotting: bool,
    options: &RunOptions,
) -> (Vec<f64>, f64, f64, Vec<SpotFireEvent>, RunStatus) {
    let n = grid.n;
    let total = n * n;
    let bands = options.wind_classes.as_ref().map_or(1, |(k, _)| *k);
    let n_hours = params_by_hour_veg.len() / (6 * bands);
    let mut arrival = vec![f64::INFINITY; total];
    let mut pq = BinaryHeap::with_capacity(n * 4);
    let mut status = RunStatus {
        last_spot_hour: -1,
        first_outside: f64::INFINITY,
        outside_count: 0,
        can_resume: true,
    };
    let mut prior_spots = 0;
    if let Some((times, until, last, count)) = &options.resume {
        status.last_spot_hour = *last;
        prior_spots = *count;
        for (idx, bytes) in times.chunks_exact(8).enumerate() {
            let time = f64::from_ne_bytes(bytes.try_into().unwrap());
            arrival[idx] = time;
            if time.is_finite() && time >= *until && grid.veg[idx] != NONBURNABLE {
                pq.push(HeapNode { time, idx });
            }
        }
    } else {
        // One queue and one spotting budget for all simultaneous sources.
        for &(row, col) in starts {
            let idx = row * n + col;
            if grid.veg[idx] != NONBURNABLE && arrival[idx].is_infinite() {
                arrival[idx] = 0.0;
                pq.push(HeapNode { time: 0.0, idx });
            }
        }
    }
    let mut max_intensity = 0.0f64;
    let mut max_flame = 0.0f64;
    let mut spot_events: Vec<SpotFireEvent> = Vec::new();

    while let Some(HeapNode { time: t_curr, idx }) = pq.pop() {
        if t_curr > arrival[idx] || t_curr >= max_time_s {
            continue;
        }

        let r = idx / n;
        let c = idx % n;
        let hr_idx = ((t_curr / 3600.0).floor() as usize).min(n_hours.saturating_sub(1));
        let veg_id = grid.veg[idx];
        let band = options
            .wind_classes
            .as_ref()
            .map_or(0, |(_, ids)| usize::from(ids[hr_idx * total + idx]));
        let rate_index = hr_idx * bands + band;
        let p = &params_by_hour_veg[rate_index * 6 + veg_id];

        if p.intensity > max_intensity {
            max_intensity = p.intensity;
        }
        if p.flame > max_flame {
            max_flame = p.flame;
        }
        if p.r_head <= 1e-5 {
            continue;
        }

        let z_curr = grid.elev[idx];
        let r_isize = r as isize;
        let c_isize = c as isize;
        let n_isize = n as isize;

        for (&(dr, dc, dist_mult, _), &r_dir) in NEIGHBORS_16.iter().zip(&p.directional_rates) {
            let nr = r_isize + dr;
            let nc = c_isize + dc;
            if nr < 0 || nr >= n_isize || nc < 0 || nc >= n_isize {
                continue;
            }
            let nidx = (nr as usize) * n + (nc as usize);
            // A knight move crosses two intermediate cells along its longer axis.
            if arrival[nidx] <= t_curr || grid.veg[nidx] == NONBURNABLE {
                continue;
            }
            let blocked = |r: usize, c: usize| grid.veg[r * n + c] == NONBURNABLE;
            if dr.abs() == 2 {
                let mid = (r + nr as usize) / 2;
                if blocked(mid, c) || blocked(mid, nc as usize) {
                    continue;
                }
            } else if dc.abs() == 2 {
                let mid = (c + nc as usize) / 2;
                if blocked(r, mid) || blocked(nr as usize, mid) {
                    continue;
                }
            }
            let dist_m = cell_size_m * dist_mult;

            let dz = grid.elev[nidx] - z_curr;
            let slope_tan = dz / dist_m;
            let slope_mult = if slope_tan > 0.0 {
                (1.0 + 4.5 * slope_tan.powf(1.6)).min(2.8)
            } else {
                (1.0 + 1.2 * slope_tan).max(0.55)
            };

            let eff_rate = (r_dir * slope_mult).max(0.01);
            let t_next = t_curr + dist_m / eff_rate;

            if t_next < arrival[nidx] && (options.save_frontier || t_next <= max_time_s) {
                arrival[nidx] = t_next;
                pq.push(HeapNode {
                    time: t_next,
                    idx: nidx,
                });
            }
        }

        let physical = options.transport.is_some();
        let min_distance = if physical { 100.0 } else { cell_size_m * 2.2 };
        if enable_spotting
            && p.spotting_m >= min_distance
            && p.intensity >= 1500.0
            && (hr_idx as isize) > status.last_spot_hour
            && prior_spots + spot_events.len() < 12
        {
            let distance = if physical {
                p.spotting_m
            } else {
                p.spotting_m.min(cell_size_m * (grid.center as f64 * 0.75))
            };
            let speed = options.transport.as_ref().map_or(8.0, |v| v[rate_index]);
            if physical {
                status.last_spot_hour = hr_idx as isize;
            }
            for &(offset, fraction) in &[(-10.0f64, 0.72), (0.0, 1.0), (10.0, 0.78)] {
                let flight = if physical {
                    distance * fraction
                } else {
                    distance
                };
                let landing = t_curr + 420.0 + flight / speed;
                if landing > max_time_s {
                    // A longer run may admit an ember that this run omitted.
                    status.can_resume = false;
                    continue;
                }
                status.last_spot_hour = hr_idx as isize;
                let angle = (p.bearing + offset).to_radians();
                let cells = distance * fraction / cell_size_m;
                let sr = r_isize - (cells * angle.cos()).round_ties_even() as isize;
                let sc = c_isize + (cells * angle.sin()).round_ties_even() as isize;
                if sr < 0 || sr >= n_isize || sc < 0 || sc >= n_isize {
                    if physical {
                        status.outside_count += 1;
                        status.first_outside = status.first_outside.min(landing);
                    }
                    continue;
                }
                let sidx = (sr as usize) * n + sc as usize;
                if grid.veg[sidx] != NONBURNABLE && landing < arrival[sidx] {
                    arrival[sidx] = landing;
                    pq.push(HeapNode {
                        time: landing,
                        idx: sidx,
                    });
                    spot_events.push(SpotFireEvent {
                        src_lat: grid.lat[r],
                        src_lon: grid.lon[c],
                        dst_lat: grid.lat[sr as usize],
                        dst_lon: grid.lon[sc as usize],
                        arrival_hours: landing / 3600.0,
                        distance_m: distance * fraction,
                    });
                }
            }
        }
    }

    (arrival, max_intensity, max_flame, spot_events, status)
}

// ---------------------------------------------------------------------------
// Python-exposed functions
// ---------------------------------------------------------------------------

#[pyfunction]
fn estimate_elevation(latitude: f64, longitude: f64) -> f64 {
    estimate_elevation_core(latitude, longitude)
}

#[pyfunction]
fn estimate_elevation_grid(py: Python<'_>, lats: Vec<f64>, lons: Vec<f64>) -> Vec<f64> {
    py.allow_threads(|| {
        lats.par_iter()
            .zip(lons.par_iter())
            .map(|(&lat, &lon)| estimate_elevation_core(lat, lon))
            .collect()
    })
}

#[pyfunction]
fn is_in_california(latitude: f64, longitude: f64) -> bool {
    is_in_california_core(latitude, longitude)
}

#[pyfunction]
fn is_in_california_grid(py: Python<'_>, lats: Vec<f64>, lons: Vec<f64>) -> Vec<bool> {
    py.allow_threads(|| {
        lats.par_iter()
            .zip(lons.par_iter())
            .map(|(&lat, &lon)| is_in_california_core(lat, lon))
            .collect()
    })
}

type SpreadRow = (f64, f64, f64, f64, f64, f64);
#[derive(FromPyObject)]
enum Landscape {
    Packed((PyBackedBytes, PyBackedBytes)),
    Lists((Vec<f64>, Vec<usize>)),
}

fn parse_table(rows: &[SpreadRow]) -> Vec<SpreadParams> {
    rows.iter()
        .copied()
        .map(|(r_head, lb, bearing, intensity, flame, spotting_m)| {
            let ecc = (1.0 - 1.0 / (lb * lb)).max(0.0).sqrt();
            let directional_rates = NEIGHBORS_16.map(|(_, _, _, angle)| {
                let cos = (angle - bearing).to_radians().cos();
                r_head * ((1.0 - ecc) / (1.0 - ecc * cos).max(1e-6))
            });
            SpreadParams {
                r_head,
                directional_rates,
                bearing,
                intensity,
                flame,
                spotting_m,
            }
        })
        .collect()
}

fn float_bytes<'py>(py: Python<'py>, values: &[f64]) -> PyResult<Bound<'py, PyBytes>> {
    PyBytes::new_with(py, std::mem::size_of_val(values), |buf| {
        for (out, val) in buf.chunks_exact_mut(8).zip(values) {
            out.copy_from_slice(&val.to_ne_bytes());
        }
        Ok(())
    })
}

// Return raw cells so both engines use a single Python implementation for exact
// polygonization, cumulative arrival frames and ensemble distributions.
#[pyfunction]
#[pyo3(signature = (ig_lat, ig_lon, time_hours, cell_size_m, grid_radius_cells, spread_table, enable_spotting, landscape = None, *, starts=None, packed=false, wind_classes=None, transport=None, save_frontier=false, resume=None))]
fn spread_grid<'py>(
    py: Python<'py>,
    ig_lat: f64,
    ig_lon: f64,
    time_hours: f64,
    cell_size_m: f64,
    grid_radius_cells: usize,
    spread_table: Vec<SpreadRow>,
    enable_spotting: bool,
    landscape: Option<Landscape>,
    starts: Option<Vec<(usize, usize)>>,
    packed: bool,
    wind_classes: Option<(usize, PyBackedBytes)>,
    transport: Option<Vec<f64>>,
    save_frontier: bool,
    resume: Option<Frontier>,
) -> PyResult<Bound<'py, PyDict>> {
    if !time_hours.is_finite() || time_hours <= 0.0 {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "Invalid spread duration",
        ));
    }
    if spread_table.is_empty() || spread_table.len() % 6 != 0 {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "Expected 6 fuel rows per hour",
        ));
    }
    let (grid, arrival, intensity, flame, spots, status) =
        py.allow_threads(|| -> PyResult<_> {
            let grid =
                TerrainGrid::build(ig_lat, ig_lon, cell_size_m, grid_radius_cells, landscape)?;
            let starts = starts.unwrap_or_else(|| vec![(grid.center, grid.center)]);
            if starts.len() > MAX_IGNITIONS
                || starts.iter().any(|&(r, c)| r >= grid.n || c >= grid.n)
            {
                return Err(pyo3::exceptions::PyValueError::new_err(
                    "Invalid start cells",
                ));
            }
            let rows = spread_table.len() / 6;
            let total = grid.n * grid.n;
            if let Some((bands, ids)) = &wind_classes {
                if !(1..=255).contains(bands)
                    || rows % bands != 0
                    || ids.len() != (rows / bands) * total
                    || ids.iter().any(|&id| usize::from(id) >= *bands)
                {
                    return Err(pyo3::exceptions::PyValueError::new_err(
                        "Invalid wind classes",
                    ));
                }
            }
            if let Some(speeds) = &transport {
                if speeds.len() != rows || speeds.iter().any(|v| !v.is_finite() || *v <= 0.0) {
                    return Err(pyo3::exceptions::PyValueError::new_err(
                        "Invalid ember transport",
                    ));
                }
            }
            if let Some((times, until, _, count)) = &resume {
                if times.len() != total * 8
                    || !until.is_finite()
                    || *until <= 0.0
                    || *until >= time_hours * 3600.0
                    || *count > 14
                {
                    return Err(pyo3::exceptions::PyValueError::new_err(
                        "Invalid spread frontier",
                    ));
                }
            }
            let params = parse_table(&spread_table);
            let opts = RunOptions {
                wind_classes: wind_classes.as_ref().map(|(k, ids)| (*k, &ids[..])),
                transport: transport.as_deref(),
                save_frontier,
                resume: resume
                    .as_ref()
                    .map(|(times, end, hr, count)| (&times[..], *end, *hr, *count)),
            };
            let (arrival, intensity, flame, spots, status) = run_dijkstra_core(
                &grid,
                cell_size_m,
                time_hours * 3600.0,
                &params,
                &starts,
                enable_spotting,
                &opts,
            );
            Ok((grid, arrival, intensity, flame, spots, status))
        })?;
    let out = PyDict::new(py);
    if packed {
        out.set_item("arrival", float_bytes(py, &arrival)?)?;
        out.set_item("elevation", float_bytes(py, &grid.elev)?)?;
        let vegetation = PyBytes::new_with(py, grid.veg.len(), |buf| {
            for (out, value) in buf.iter_mut().zip(&grid.veg) {
                *out = *value as u8;
            }
            Ok(())
        })?;
        out.set_item("vegetation", vegetation)?;
    } else {
        out.set_item("elevation", grid.elev)?;
        out.set_item("vegetation", grid.veg)?;
        out.set_item("arrival", arrival)?;
    }
    out.set_item("intensity", intensity)?;
    out.set_item("flame", flame)?;
    let events: Vec<_> = spots
        .into_iter()
        .map(|s| {
            (
                s.src_lat,
                s.src_lon,
                s.dst_lat,
                s.dst_lon,
                s.arrival_hours,
                s.distance_m,
            )
        })
        .collect();
    out.set_item("spots", events)?;
    out.set_item("last_spot_hour", status.last_spot_hour)?;
    out.set_item("spots_outside_grid", status.outside_count)?;
    out.set_item("outside_seconds", status.first_outside)?;
    out.set_item("can_resume", status.can_resume)?;
    Ok(out)
}

/// Return per-cell member counts and per-member burned cell totals in input order.
#[pyfunction]
#[pyo3(signature = (ig_lat, ig_lon, time_hours, cell_size_m, grid_radius_cells, member_tables, landscape = None, *, probe=false))]
fn ensemble_grid(
    py: Python<'_>,
    ig_lat: f64,
    ig_lon: f64,
    time_hours: f64,
    cell_size_m: f64,
    grid_radius_cells: usize,
    member_tables: Vec<Vec<SpreadRow>>,
    landscape: Option<Landscape>,
    probe: bool,
) -> PyResult<Option<(Vec<usize>, Vec<usize>)>> {
    if !time_hours.is_finite()
        || time_hours <= 0.0
        || member_tables.is_empty()
        || member_tables.len() > MAX_ENSEMBLE_MEMBERS
        || member_tables.iter().any(|t| t.len() != 6)
    {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "Expected a positive duration and 1 to 1024 members with 6 fuel rows each",
        ));
    }
    py.allow_threads(|| {
        let grid = TerrainGrid::build(ig_lat, ig_lon, cell_size_m, grid_radius_cells, landscape)?;
        let max_time = time_hours * 3600.0;
        let n = grid.n;
        let starts = [(grid.center, grid.center)];
        // Bound temporary grid storage by the pool size, not the number of members.
        // Indexed chunks preserve member order regardless of Rayon scheduling.
        let chunk_size = member_tables
            .len()
            .div_ceil(rayon::current_num_threads().min(32));
        let clipped = AtomicBool::new(false);
        let chunks: Vec<_> = member_tables
            .par_chunks(chunk_size)
            .map(|tables| {
                let mut counts = vec![0usize; n * n];
                let mut totals = Vec::with_capacity(tables.len());
                for table in tables {
                    if probe && clipped.load(AtomicOrdering::Relaxed) {
                        break;
                    }
                    let (arrival, _, _, _, _) = run_dijkstra_core(
                        &grid,
                        cell_size_m,
                        max_time,
                        &parse_table(table),
                        &starts,
                        false,
                        &RunOptions::default(),
                    );
                    // A probe is requested only if a larger analytical grid is guaranteed.
                    if probe
                        && (0..n).any(|i| {
                            arrival[i].is_finite()
                                || arrival[n * (n - 1) + i].is_finite()
                                || arrival[i * n].is_finite()
                                || arrival[(i + 1) * n - 1].is_finite()
                        })
                    {
                        clipped.store(true, AtomicOrdering::Relaxed);
                        break;
                    }
                    let mut total = 0;
                    for (count, t) in counts.iter_mut().zip(arrival) {
                        if t.is_finite() && t <= max_time {
                            *count += 1;
                            total += 1;
                        }
                    }
                    totals.push(total);
                }
                (counts, totals)
            })
            .collect();
        if clipped.load(AtomicOrdering::Relaxed) {
            return Ok(None);
        }
        let mut counts = vec![0usize; n * n];
        let mut totals = Vec::with_capacity(member_tables.len());
        for (partial, members) in chunks {
            for (count, value) in counts.iter_mut().zip(partial) {
                *count += value;
            }
            totals.extend(members);
        }
        Ok(Some((counts, totals)))
    })
}

#[pyfunction]
fn core_info(py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("engine", "rust_pyo3_rayon")?;
    d.set_item("version", env!("CARGO_PKG_VERSION"))?;
    d.set_item("directions", 16)?;
    d.set_item("spotting_2d", true)?;
    d.set_item("max_ignitions", MAX_IGNITIONS)?;
    d.set_item("max_ensemble_members", MAX_ENSEMBLE_MEMBERS)?;
    d.set_item("rayon_threads", rayon::current_num_threads())?;
    Ok(d)
}

#[pymodule]
fn _ca_climate_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<discovery::DiscoveryForest>()?;
    history::register(m)?;
    m.add_function(wrap_pyfunction!(embers::trace_embers, m)?)?;
    m.add_function(wrap_pyfunction!(front::advance_ellipse, m)?)?;
    m.add_function(wrap_pyfunction!(front::advance_front, m)?)?;
    m.add_function(wrap_pyfunction!(front::advance_batch, m)?)?;
    raster::register(m)?;
    statewide::register(m)?;
    m.add("GRID_PHYSICS", true)?;
    m.add("MAX_IGNITIONS", MAX_IGNITIONS)?;
    m.add("MAX_ENSEMBLE_MEMBERS", MAX_ENSEMBLE_MEMBERS)?;
    m.add_function(wrap_pyfunction!(estimate_elevation, m)?)?;
    m.add_function(wrap_pyfunction!(estimate_elevation_grid, m)?)?;
    m.add_function(wrap_pyfunction!(is_in_california, m)?)?;
    m.add_function(wrap_pyfunction!(is_in_california_grid, m)?)?;
    m.add_function(wrap_pyfunction!(spread_grid, m)?)?;
    m.add_function(wrap_pyfunction!(ensemble_grid, m)?)?;
    m.add_function(wrap_pyfunction!(core_info, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn multi_source_front_respects_barriers_and_earliest_arrival() {
        let n = 9;
        let mut grid = TerrainGrid {
            n,
            center: 4,
            lat: vec![0.0; n],
            lon: vec![0.0; n],
            elev: vec![50.0; n * n],
            veg: vec![0; n * n],
        };
        // A full row separates the southern strip from both ignitions.
        grid.veg[6 * n..7 * n].fill(NONBURNABLE);
        let rates = parse_table(&[(1.0, 1.0, 45.0, 500.0, 1.0, 0.0); 6]);
        let run = |starts: &[(usize, usize)]| {
            run_dijkstra_core(
                &grid,
                100.0,
                3600.0,
                &rates,
                starts,
                false,
                &RunOptions::default(),
            )
            .0
        };
        let both = run(&[(1, 1), (1, 7), (1, 7), (6, 1)]);
        let left = run(&[(1, 1)]);
        let right = run(&[(1, 7)]);
        for i in 0..n * n {
            assert_eq!(both[i], left[i].min(right[i]));
        }
        assert_eq!(both[n + 4], 300.0);
        assert!(both[6 * n..].iter().all(|x| x.is_infinite()));
        assert!(run(&[]).iter().all(|x| x.is_infinite()));
    }
}
