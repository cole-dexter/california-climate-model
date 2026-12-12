//! Instantaneous wildfire and thermal screens for one frame of map cells.
//! Keep these in sync with the Python reference in src/climate/statewide.py.

use pyo3::prelude::*;
use rayon::prelude::*;

type Weather = (f64, f64, f64); // temperature (°C), relative humidity (%), wind speed (m/s)
type Screens = (f64, f64, f64, f64, f64);

/// Fosberg (1978). Convert to Fahrenheit and mph before computing equilibrium moisture.
fn fosberg(t_f: f64, rh: f64, wind: f64) -> f64 {
    let moisture = if rh < 10.0 {
        0.03229 + 0.281073 * rh - 0.000578 * rh * t_f
    } else if rh <= 50.0 {
        2.22749 + 0.160107 * rh - 0.01478 * t_f
    } else {
        21.0606 + 0.005565 * rh.powi(2) - 0.00035 * rh * t_f - 0.483199 * rh
    };
    let r = moisture.max(0.0) / 30.0;
    let damping = 1.0 - 2.0 * r + 1.5 * r.powi(2) - 0.5 * r.powi(3);
    (damping * (1.0 + (wind * 2.23694).powi(2)).sqrt() / 0.3002).clamp(0.0, 100.0)
}

/// Same shade heat screen as the hourly outlook, including the dry-bulb fallback.
fn heat_exposure(temp: f64, t_f: f64, rh: f64) -> f64 {
    if !(26.7..=50.0).contains(&temp) {
        return temp;
    }
    let simple = 0.5 * (t_f + 61.0 + (t_f - 68.0) * 1.2 + rh * 0.094);
    let hi = if (simple + t_f) / 2.0 < 80.0 {
        simple
    } else {
        let t2 = t_f.powi(2);
        let h2 = rh.powi(2);
        let mut estimate = -42.379 + 2.04901523 * t_f + 10.14333127 * rh
            - 0.22475541 * t_f * rh
            - 0.00683783 * t2
            - 0.05481717 * h2
            + 0.00122874 * t2 * rh
            + 0.00085282 * t_f * h2
            - 0.00000199 * t2 * h2;
        if rh < 13.0 && (80.0..=112.0).contains(&t_f) {
            estimate -= ((13.0 - rh) / 4.0) * ((17.0 - (t_f - 95.0).abs()) / 17.0).sqrt();
        } else if rh > 85.0 && (80.0..=87.0).contains(&t_f) {
            estimate += ((rh - 85.0) / 10.0) * ((87.0 - t_f) / 5.0);
        }
        estimate
    };
    temp.max((hi - 32.0) * 5.0 / 9.0)
}

fn wet_bulb(temp: f64, rh: f64) -> f64 {
    let r = rh.clamp(5.0, 100.0);
    temp * (0.151977 * (r + 8.313659).sqrt()).atan() + (temp + r).atan() - (r - 1.676331).atan()
        + 0.00391838 * r.powf(1.5) * (0.023101 * r).atan()
        - 4.686035
}

fn wind_chill(temp: f64, wind: f64) -> f64 {
    let kmh = wind * 3.6;
    if temp > 10.0 || kmh < 4.8 {
        return temp;
    }
    let v = kmh.powf(0.16);
    temp.min(13.12 + 0.6215 * temp - 11.37 * v + 0.3965 * temp * v)
}

fn compute((temp, rh, wind): Weather) -> Option<Screens> {
    if !(-100.0..=70.0).contains(&temp)
        || !(0.0..=100.0).contains(&rh)
        || !(0.0..=150.0).contains(&wind)
    {
        return None;
    }
    let rh = rh.max(0.5); // AtmosphericConditions uses the same minimum.
    let temp_f = temp * 9.0 / 5.0 + 32.0;
    // Recompute from original samples, never the rounded VPD sent to the browser.
    let saturation = 0.61078 * (17.27 * temp / (temp + 237.3)).exp();
    let vpd = (saturation - saturation * rh / 100.0).max(0.0);
    Some((
        fosberg(temp_f, rh, wind),
        vpd * 10.0 * wind,
        heat_exposure(temp, temp_f, rh),
        wet_bulb(temp, rh),
        wind_chill(temp, wind),
    ))
}

/// Batch of (°C, %RH, m/s) in the same order as the map. Invalid cells stay missing.
#[pyfunction]
fn statewide_hazards(py: Python<'_>, weather: Vec<Weather>) -> Vec<Option<Screens>> {
    // Keep Python objects outside the Rayon task. Coarse chunks limit scheduling
    // overhead on the small live grid and shared homelab hosts.
    py.allow_threads(move || {
        weather
            .into_par_iter()
            .with_min_len(64)
            .map(compute)
            .collect()
    })
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(statewide_hazards, m)?)?;
    Ok(())
}
