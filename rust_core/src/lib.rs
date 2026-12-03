//! High-performance Rust compute kernel for California Climate Model.
//!
//! Accelerates:
//! 1. Analytical California DEM (`estimate_elevation`, `estimate_elevation_grid`)
//! 2. California state boundary ray-casting (`is_in_california`, `is_in_california_grid`)
//! 3. 16-direction anisotropic 2D terrain-aware Dijkstra Rothermel fire spread,
//!    downwind Albini (1979) ember-spotting jumps, and multi-hour isochrones
//! 4. Rayon-parallelized (zero-GIL) Monte Carlo wildfire burn-probability ensembles

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use rayon::prelude::*;
use std::cmp::Ordering;
use std::collections::BinaryHeap;
use std::f64::consts::{PI, SQRT_2};
use std::time::Instant;

const METERS_PER_DEG_LAT: f64 = 111_320.0;
const SQ_METERS_PER_ACRE: f64 = 4046.8564;
const SQRT_5: f64 = 2.23606797749979;

const VEG_NAMES: [&str; 6] = [
    "chaparral",
    "grassland",
    "coniferous_forest",
    "oak_woodland",
    "desert_shrub",
    "agricultural",
];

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
    (-1, 0, 1.0, 0.0),               // N
    (-2, 1, SQRT_5, 26.565051),      // NNE
    (-1, 1, SQRT_2, 45.0),           // NE
    (-1, 2, SQRT_5, 63.434949),      // ENE
    (0, 1, 1.0, 90.0),               // E
    (1, 2, SQRT_5, 116.565051),      // ESE
    (1, 1, SQRT_2, 135.0),           // SE
    (2, 1, SQRT_5, 153.434949),      // SSE
    (1, 0, 1.0, 180.0),              // S
    (2, -1, SQRT_5, 206.565051),     // SSW
    (1, -1, SQRT_2, 225.0),          // SW
    (1, -2, SQRT_5, 243.434949),     // WSW
    (0, -1, 1.0, 270.0),             // W
    (-1, -2, SQRT_5, 296.565051),    // WNW
    (-1, -1, SQRT_2, 315.0),         // NW
    (-2, -1, SQRT_5, 333.434949),    // NNW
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
        let shasta_d2 =
            ((latitude - 41.41) / 0.45).powi(2) + ((longitude + 122.19) / 0.55).powi(2);
        let lassen_d2 =
            ((latitude - 40.49) / 0.45).powi(2) + ((longitude + 121.50) / 0.55).powi(2);
        let klamath_d2 =
            ((latitude - 41.20) / 0.85).powi(2) + ((longitude + 123.10) / 0.70).powi(2);
        elev += 2600.0 * (-shasta_d2).exp()
            + 1900.0 * (-lassen_d2).exp()
            + 1250.0 * (-klamath_d2).exp();
    }

    let san_bernardino_d2 =
        ((latitude - 34.18) / 0.32).powi(2) + ((longitude + 117.0) / 0.75).powi(2);
    let san_jacinto_d2 =
        ((latitude - 33.75) / 0.35).powi(2) + ((longitude + 116.7) / 0.40).powi(2);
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
    ecc: f64,
    heading_rad: f64,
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
            .then_with(|| self.idx.cmp(&other.idx))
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
    fn build(ig_lat: f64, ig_lon: f64, cell_size_m: f64, radius: usize) -> Self {
        let n = 2 * radius + 1;
        let total = n * n;
        let meters_per_deg_lon = METERS_PER_DEG_LAT * ig_lat.to_radians().cos().max(0.1);
        let dlat = cell_size_m / METERS_PER_DEG_LAT;
        let dlon = cell_size_m / meters_per_deg_lon;

        let mut lat = vec![0.0; total];
        let mut lon = vec![0.0; total];
        let mut elev = vec![0.0; total];
        let mut veg = vec![0usize; total];

        for r in 0..n {
            let lat_r = ig_lat + (radius as isize - r as isize) as f64 * dlat;
            let row_off = r * n;
            for c in 0..n {
                let lon_c = ig_lon + (c as isize - radius as isize) as f64 * dlon;
                let idx = row_off + c;
                let z = estimate_elevation_core(lat_r, lon_c);
                lat[idx] = lat_r;
                lon[idx] = lon_c;
                elev[idx] = z;
                veg[idx] = determine_vegetation_id(lat_r, lon_c, z);
            }
        }

        Self {
            n,
            center: radius,
            lat,
            lon,
            elev,
            veg,
        }
    }
}

/// 16-connected anisotropic Dijkstra fire spread with optional Albini (1979)
/// downwind ember spotting jumps.
fn run_dijkstra_core(
    grid: &TerrainGrid,
    cell_size_m: f64,
    max_time_s: f64,
    params_by_hour_veg: &[SpreadParams],
    n_hours: usize,
    enable_spotting: bool,
) -> (Vec<f64>, f64, f64, Vec<SpotFireEvent>) {
    let n = grid.n;
    let total = n * n;
    let center_idx = grid.center * n + grid.center;

    let mut arrival = vec![f64::INFINITY; total];
    arrival[center_idx] = 0.0;

    let mut pq = BinaryHeap::with_capacity(n * 4);
    pq.push(HeapNode {
        time: 0.0,
        idx: center_idx,
    });

    let mut max_intensity = 0.0f64;
    let mut max_flame = 0.0f64;
    let mut spot_events: Vec<SpotFireEvent> = Vec::new();
    let mut last_spot_hour: isize = -1;

    while let Some(HeapNode { time: t_curr, idx }) = pq.pop() {
        if t_curr > arrival[idx] || t_curr >= max_time_s {
            continue;
        }

        let r = idx / n;
        let c = idx % n;
        let hr_idx = ((t_curr / 3600.0).floor() as usize).min(n_hours.saturating_sub(1));
        let veg_id = grid.veg[idx];
        let p = params_by_hour_veg[hr_idx * 6 + veg_id];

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

        for &(dr, dc, dist_mult, bearing_deg) in &NEIGHBORS_16 {
            let nr = r_isize + dr;
            let nc = c_isize + dc;
            if nr < 0 || nr >= n_isize || nc < 0 || nc >= n_isize {
                continue;
            }
            let nidx = (nr as usize) * n + (nc as usize);
            let dist_m = cell_size_m * dist_mult;

            let theta_diff = bearing_deg.to_radians() - p.heading_rad;
            let dir_factor = (1.0 - p.ecc) / (1.0 - p.ecc * theta_diff.cos()).max(1e-6);
            let r_dir = p.r_head * dir_factor;

            let dz = grid.elev[nidx] - z_curr;
            let slope_tan = dz / dist_m;
            let slope_mult = if slope_tan > 0.0 {
                (1.0 + 4.5 * slope_tan.powf(1.6)).min(2.8)
            } else {
                (1.0 + 1.2 * slope_tan).max(0.55)
            };

            let eff_rate = (r_dir * slope_mult).max(0.01);
            let t_next = t_curr + dist_m / eff_rate;

            if t_next < arrival[nidx] && t_next <= max_time_s {
                arrival[nidx] = t_next;
                pq.push(HeapNode {
                    time: t_next,
                    idx: nidx,
                });
            }
        }

        // Downwind ember spotting (Albini 1979) during crown fire / high intensity runs
        if enable_spotting
            && p.spotting_m >= (cell_size_m * 2.2)
            && p.intensity >= 1500.0
            && (hr_idx as isize) > last_spot_hour
            && spot_events.len() < 12
        {
            // Project 3 deterministic ember landings along the downwind fan (-12, 0, +12 deg)
            let spot_dist = p.spotting_m.min(cell_size_m * (grid.center as f64 * 0.75));
            let loft_delay_s = 420.0 + spot_dist / 8.0; // lofting + ignition buildup (~7-12 min)
            let t_spot = t_curr + loft_delay_s;

            if t_spot <= max_time_s {
                last_spot_hour = hr_idx as isize;
                for &(angle_off, dist_frac) in &[(-10.0f64, 0.72), (0.0, 1.0), (10.0, 0.78)] {
                    let b_rad = p.heading_rad + angle_off.to_radians();
                    let d_cells = (spot_dist * dist_frac) / cell_size_m;
                    // row increases southward (-cos), col increases eastward (+sin)
                    let sr = r_isize - (d_cells * b_rad.cos()).round() as isize;
                    let sc = c_isize + (d_cells * b_rad.sin()).round() as isize;
                    if sr >= 0 && sr < n_isize && sc >= 0 && sc < n_isize {
                        let sidx = (sr as usize) * n + (sc as usize);
                        if t_spot < arrival[sidx] {
                            arrival[sidx] = t_spot;
                            pq.push(HeapNode {
                                time: t_spot,
                                idx: sidx,
                            });
                            spot_events.push(SpotFireEvent {
                                src_lat: grid.lat[idx],
                                src_lon: grid.lon[idx],
                                dst_lat: grid.lat[sidx],
                                dst_lon: grid.lon[sidx],
                                arrival_hours: t_spot / 3600.0,
                                distance_m: spot_dist * dist_frac,
                            });
                        }
                    }
                }
            }
        }
    }

    (arrival, max_intensity, max_flame, spot_events)
}

fn mask_to_ring(
    mask: &[bool],
    grid: &TerrainGrid,
    ig_lat: f64,
    ig_lon: f64,
    n_sectors: usize,
) -> Vec<[f64; 2]> {
    let mut sum_lat = 0.0;
    let mut sum_lon = 0.0;
    let mut count = 0usize;

    for (i, &burned) in mask.iter().enumerate() {
        if burned {
            sum_lat += grid.lat[i];
            sum_lon += grid.lon[i];
            count += 1;
        }
    }

    if count < 3 {
        let d = 0.002;
        return vec![
            [round5(ig_lon), round5(ig_lat + d)],
            [round5(ig_lon + d), round5(ig_lat)],
            [round5(ig_lon), round5(ig_lat - d)],
            [round5(ig_lon - d), round5(ig_lat)],
            [round5(ig_lon), round5(ig_lat + d)],
        ];
    }

    let cy = sum_lat / (count as f64);
    let cx = sum_lon / (count as f64);
    let two_pi = 2.0 * PI;

    let mut sector_max_r = vec![0.0f64; n_sectors];
    let mut sector_pt: Vec<Option<[f64; 2]>> = vec![None; n_sectors];

    for (i, &burned) in mask.iter().enumerate() {
        if !burned {
            continue;
        }
        let dy = grid.lat[i] - cy;
        let dx = grid.lon[i] - cx;
        let mut ang = dy.atan2(dx) % two_pi;
        if ang < 0.0 {
            ang += two_pi;
        }
        let idx = ((ang / two_pi * n_sectors as f64) as usize) % n_sectors;
        let dist = dx.hypot(dy);
        if dist >= sector_max_r[idx] {
            sector_max_r[idx] = dist;
            sector_pt[idx] = Some([round5(grid.lon[i]), round5(grid.lat[i])]);
        }
    }

    let mut coords: Vec<[f64; 2]> = sector_pt.into_iter().flatten().collect();
    if let Some(&first) = coords.first() {
        coords.push(first);
    }
    coords
}

#[inline]
fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

#[inline]
fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

#[inline]
fn round5(v: f64) -> f64 {
    (v * 100_000.0).round() / 100_000.0
}

fn ring_to_geojson_py<'py>(
    py: Python<'py>,
    ring: &[[f64; 2]],
    label: &str,
    time_hours: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let props = PyDict::new(py);
    props.set_item("label", label)?;
    props.set_item("time_hours", time_hours)?;

    let py_ring = PyList::empty(py);
    for pt in ring {
        py_ring.append([pt[0], pt[1]])?;
    }
    let coords = PyList::empty(py);
    coords.append(py_ring)?;

    let geom = PyDict::new(py);
    geom.set_item("type", "Polygon")?;
    geom.set_item("coordinates", coords)?;

    let feat = PyDict::new(py);
    feat.set_item("type", "Feature")?;
    feat.set_item("properties", props)?;
    feat.set_item("geometry", geom)?;
    Ok(feat)
}

fn percentile_sorted(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    if sorted.len() == 1 {
        return sorted[0];
    }
    let pos = (p / 100.0) * (sorted.len() - 1) as f64;
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    let frac = pos - lo as f64;
    sorted[lo] * (1.0 - frac) + sorted[hi] * frac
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

/// High-speed 16-direction anisotropic 2D terrain-aware Dijkstra Rothermel fire spread simulator
/// with optional Albini (1979) downwind ember spotting jumps.
///
/// `spread_table`: list of `(r_head, lb, heading_deg, intensity_kw_m, flame_m, spotting_m)`
/// with length `n_hours * 6` (indexed by `hour_idx * 6 + veg_id`).
#[pyfunction]
#[pyo3(signature = (ig_lat, ig_lon, time_hours, cell_size_m, grid_radius_cells, spread_table, n_hours, enable_spotting = true))]
fn simulate_2d_dijkstra<'py>(
    py: Python<'py>,
    ig_lat: f64,
    ig_lon: f64,
    time_hours: f64,
    cell_size_m: f64,
    grid_radius_cells: usize,
    spread_table: Vec<(f64, f64, f64, f64, f64, f64)>,
    n_hours: usize,
    enable_spotting: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let t0 = Instant::now();
    let params: Vec<SpreadParams> = spread_table
        .into_iter()
        .map(|(r_head, lb, heading_deg, intensity, flame, spotting_m)| {
            let ecc = (1.0 - 1.0 / (lb * lb)).max(0.0).sqrt();
            SpreadParams {
                r_head,
                ecc,
                heading_rad: heading_deg.to_radians(),
                intensity,
                flame,
                spotting_m,
            }
        })
        .collect();

    let max_time_s = time_hours * 3600.0;

    let (
        grid,
        arrival,
        max_intensity,
        max_flame,
        burned_cells,
        main_ring,
        iso_results,
        spot_events,
    ) = py.allow_threads(|| {
        let grid = TerrainGrid::build(ig_lat, ig_lon, cell_size_m, grid_radius_cells);
        let (arrival, max_intensity, max_flame, spot_events) =
            run_dijkstra_core(&grid, cell_size_m, max_time_s, &params, n_hours, enable_spotting);

        let burned_mask: Vec<bool> = arrival
            .iter()
            .map(|&t| t.is_finite() && t <= max_time_s)
            .collect();
        let burned_cells = burned_mask.iter().filter(|&&b| b).count();
        let main_ring = mask_to_ring(&burned_mask, &grid, ig_lat, ig_lon, 48);

        let max_hr = (time_hours.ceil() as usize).max(1);
        let mut step_hrs: Vec<usize> = [1, 2, 3, 4, 6, 8, 10, 12]
            .into_iter()
            .filter(|&h| h <= max_hr)
            .collect();
        if !step_hrs.contains(&max_hr) {
            step_hrs.push(max_hr);
        }

        let iso_results: Vec<(usize, f64, Vec<[f64; 2]>)> = step_hrs
            .into_iter()
            .map(|hr| {
                let cutoff = (hr as f64) * 3600.0;
                let hr_mask: Vec<bool> = arrival
                    .iter()
                    .map(|&t| t.is_finite() && t <= cutoff)
                    .collect();
                let hr_cells = hr_mask.iter().filter(|&&b| b).count();
                let hr_acres =
                    round1((hr_cells as f64) * cell_size_m * cell_size_m / SQ_METERS_PER_ACRE);
                let ring = mask_to_ring(&hr_mask, &grid, ig_lat, ig_lon, 48);
                (hr, hr_acres, ring)
            })
            .collect();

        (
            grid,
            arrival,
            max_intensity,
            max_flame,
            burned_cells,
            main_ring,
            iso_results,
            spot_events,
        )
    });

    let compute_ms = round2(t0.elapsed().as_secs_f64() * 1000.0);
    let burned_area_m2 = (burned_cells as f64) * cell_size_m * cell_size_m;
    let burned_area_acres = burned_area_m2 / SQ_METERS_PER_ACRE;
    let center_idx = grid.center * grid.n + grid.center;

    let ig_dict = PyDict::new(py);
    ig_dict.set_item("latitude", ig_lat)?;
    ig_dict.set_item("longitude", ig_lon)?;
    ig_dict.set_item("elevation_m", round1(grid.elev[center_idx]))?;

    let perim_geo = ring_to_geojson_py(py, &main_ring, "burned_perimeter", time_hours)?;

    let py_isos = PyList::empty(py);
    for (hr, hr_acres, ring) in &iso_results {
        let iso_d = PyDict::new(py);
        iso_d.set_item("hour", *hr)?;
        iso_d.set_item("burned_acres", *hr_acres)?;
        let label = format!("{}h", hr);
        iso_d.set_item("geojson", ring_to_geojson_py(py, ring, &label, *hr as f64)?)?;
        py_isos.append(iso_d)?;
    }

    let py_spots = PyList::empty(py);
    for s in &spot_events {
        let sd = PyDict::new(py);
        sd.set_item("src_lat", round5(s.src_lat))?;
        sd.set_item("src_lon", round5(s.src_lon))?;
        sd.set_item("lat", round5(s.dst_lat))?;
        sd.set_item("lon", round5(s.dst_lon))?;
        sd.set_item("arrival_hours", round2(s.arrival_hours))?;
        sd.set_item("distance_m", round1(s.distance_m))?;
        py_spots.append(sd)?;
    }

    let burned_indices: Vec<usize> = arrival
        .iter()
        .enumerate()
        .filter_map(|(i, &t)| (t.is_finite() && t <= max_time_s).then_some(i))
        .collect();
    let step = (burned_indices.len() / 120).max(1);
    let py_sample = PyList::empty(py);
    for &idx in burned_indices.iter().step_by(step) {
        let pt = PyDict::new(py);
        pt.set_item("lat", round5(grid.lat[idx]))?;
        pt.set_item("lon", round5(grid.lon[idx]))?;
        pt.set_item("arrival_hours", round2(arrival[idx] / 3600.0))?;
        pt.set_item("elevation_m", round1(grid.elev[idx]))?;
        pt.set_item("vegetation", VEG_NAMES[grid.veg[idx]])?;
        py_sample.append(pt)?;
    }

    let out = PyDict::new(py);
    out.set_item("model", "2d_terrain_rothermel_dijkstra_16dir")?;
    out.set_item("engine", "rust_pyo3")?;
    out.set_item("directions", 16)?;
    out.set_item("compute_time_ms", compute_ms)?;
    out.set_item("ignition_point", ig_dict)?;
    out.set_item("time_hours", time_hours)?;
    out.set_item("cell_size_m", cell_size_m)?;
    out.set_item("grid_dimension", grid.n)?;
    out.set_item("burned_cells", burned_cells)?;
    out.set_item("burned_area_m2", round1(burned_area_m2))?;
    out.set_item("burned_area_acres", round2(burned_area_acres))?;
    out.set_item("max_byram_intensity_kw_m", round1(max_intensity))?;
    out.set_item("max_flame_length_m", round2(max_flame))?;
    out.set_item("perimeter_geojson", perim_geo)?;
    out.set_item("isochrones", py_isos)?;
    out.set_item("spot_fires", py_spots)?;
    out.set_item("arrival_sample", py_sample)?;
    Ok(out)
}

/// Rayon-parallelized (zero-GIL) 16-direction Monte Carlo wildfire burn-probability ensemble.
#[pyfunction]
#[pyo3(signature = (ig_lat, ig_lon, time_hours, cell_size_m, grid_radius_cells, member_tables))]
fn run_monte_carlo_ensemble<'py>(
    py: Python<'py>,
    ig_lat: f64,
    ig_lon: f64,
    time_hours: f64,
    cell_size_m: f64,
    grid_radius_cells: usize,
    member_tables: Vec<Vec<(f64, f64, f64, f64, f64, f64)>>,
) -> PyResult<Bound<'py, PyDict>> {
    let t0 = Instant::now();
    let n_members = member_tables.len().max(1);
    let max_time_s = time_hours * 3600.0;

    let parsed_members: Vec<[SpreadParams; 6]> = member_tables
        .into_iter()
        .map(|tbl| {
            let mut arr = [SpreadParams {
                r_head: 0.0,
                ecc: 0.0,
                heading_rad: 0.0,
                intensity: 0.0,
                flame: 0.0,
                spotting_m: 0.0,
            }; 6];
            for (i, (r_head, lb, heading_deg, intensity, flame, spotting_m)) in
                tbl.into_iter().take(6).enumerate()
            {
                arr[i] = SpreadParams {
                    r_head,
                    ecc: (1.0 - 1.0 / (lb * lb)).max(0.0).sqrt(),
                    heading_rad: heading_deg.to_radians(),
                    intensity,
                    flame,
                    spotting_m,
                };
            }
            arr
        })
        .collect();

    let (member_acres, ring_p10, ring_p50, ring_p90) = py.allow_threads(|| {
        let grid = TerrainGrid::build(ig_lat, ig_lon, cell_size_m, grid_radius_cells);
        let total = grid.n * grid.n;
        let cell_acres = (cell_size_m * cell_size_m) / SQ_METERS_PER_ACRE;

        let member_results: Vec<(f64, Vec<bool>)> = parsed_members
            .par_iter()
            .map(|params| {
                let (arrival, _, _, _) =
                    run_dijkstra_core(&grid, cell_size_m, max_time_s, params, 1, false);
                let mut burned_count = 0usize;
                let mut mask = vec![false; total];
                for i in 0..total {
                    if arrival[i].is_finite() && arrival[i] <= max_time_s {
                        mask[i] = true;
                        burned_count += 1;
                    }
                }
                ((burned_count as f64) * cell_acres, mask)
            })
            .collect();

        let mut burn_counts = vec![0usize; total];
        let mut acres: Vec<f64> = Vec::with_capacity(n_members);
        for (a, mask) in member_results {
            acres.push(a);
            for (i, burned) in mask.into_iter().enumerate() {
                if burned {
                    burn_counts[i] += 1;
                }
            }
        }

        let denom = n_members as f64;
        let mask_p10: Vec<bool> = burn_counts.iter().map(|&c| (c as f64) / denom >= 0.10).collect();
        let mask_p50: Vec<bool> = burn_counts.iter().map(|&c| (c as f64) / denom >= 0.50).collect();
        let mask_p90: Vec<bool> = burn_counts.iter().map(|&c| (c as f64) / denom >= 0.90).collect();

        let ring_p10 = mask_to_ring(&mask_p10, &grid, ig_lat, ig_lon, 48);
        let ring_p50 = mask_to_ring(&mask_p50, &grid, ig_lat, ig_lon, 48);
        let ring_p90 = mask_to_ring(&mask_p90, &grid, ig_lat, ig_lon, 48);

        (acres, ring_p10, ring_p50, ring_p90)
    });

    let compute_ms = round2(t0.elapsed().as_secs_f64() * 1000.0);
    let mut sorted = member_acres.clone();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(Ordering::Equal));
    let mean = sorted.iter().sum::<f64>() / (sorted.len().max(1) as f64);
    let max_val = sorted.last().copied().unwrap_or(0.0);

    let stats = PyDict::new(py);
    stats.set_item("p10", round2(percentile_sorted(&sorted, 10.0)))?;
    stats.set_item("p50_median", round2(percentile_sorted(&sorted, 50.0)))?;
    stats.set_item("p90", round2(percentile_sorted(&sorted, 90.0)))?;
    stats.set_item("mean", round2(mean))?;
    stats.set_item("max", round2(max_val))?;

    let contours = PyDict::new(py);
    contours.set_item("p10_outer", ring_to_geojson_py(py, &ring_p10, "p10_outer", time_hours)?)?;
    contours.set_item("p50_median", ring_to_geojson_py(py, &ring_p50, "p50_median", time_hours)?)?;
    contours.set_item("p90_core", ring_to_geojson_py(py, &ring_p90, "p90_core", time_hours)?)?;

    let ig_dict = PyDict::new(py);
    ig_dict.set_item("latitude", ig_lat)?;
    ig_dict.set_item("longitude", ig_lon)?;

    let out = PyDict::new(py);
    out.set_item("engine", "rust_pyo3_rayon")?;
    out.set_item("directions", 16)?;
    out.set_item("compute_time_ms", compute_ms)?;
    out.set_item("ensemble_members", n_members)?;
    out.set_item("time_hours", time_hours)?;
    out.set_item("ignition_point", ig_dict)?;
    out.set_item("burned_area_acres_stats", stats)?;
    out.set_item("probability_contours_geojson", contours)?;
    Ok(out)
}

#[pyfunction]
fn core_info(py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("engine", "rust_pyo3_rayon")?;
    d.set_item("version", env!("CARGO_PKG_VERSION"))?;
    d.set_item("directions", 16)?;
    d.set_item("spotting_2d", true)?;
    d.set_item("rayon_threads", rayon::current_num_threads())?;
    Ok(d)
}

#[pymodule]
fn _ca_climate_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(estimate_elevation, m)?)?;
    m.add_function(wrap_pyfunction!(estimate_elevation_grid, m)?)?;
    m.add_function(wrap_pyfunction!(is_in_california, m)?)?;
    m.add_function(wrap_pyfunction!(is_in_california_grid, m)?)?;
    m.add_function(wrap_pyfunction!(simulate_2d_dijkstra, m)?)?;
    m.add_function(wrap_pyfunction!(run_monte_carlo_ensemble, m)?)?;
    m.add_function(wrap_pyfunction!(core_info, m)?)?;
    Ok(())
}
