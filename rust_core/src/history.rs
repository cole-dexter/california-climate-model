//! Batched hourly spread for historical cases and grid rate tables.
//!
//! Mirrors src/fire_risk/fire_indices.py. Fuel constants come from the same
//! RothermelFuelModel objects. Hours stay in chronological order within each
//! run, including the reference implementation's intermediate rounding.

use super::SpreadRow;
use pyo3::prelude::*;
use rayon::prelude::*;
use std::f64::consts::PI;

/// Round a nonnegative physical quantity like Python round(x, digits).
/// Multiplication by a power of ten can round onto a half-integer. Recover
/// the sign of the discarded residual before applying ties-to-even.
fn rounded(value: f64, scale: f64) -> f64 {
    let scaled = value * scale;
    if scaled.fract() == 0.5 {
        let remainder = value.mul_add(scale, -scaled);
        if remainder != 0.0 {
            return (scaled + 0.5_f64.copysign(remainder)) / scale;
        }
    }
    scaled.round_ties_even() / scale
}

#[derive(FromPyObject)]
struct Fuel {
    code: String,
    fuel_load_1hr: f64,
    fuel_load_10hr: f64,
    fuel_load_live: f64,
    sav_ratio: f64,
    sav_live: f64,
    fuel_bed_depth: f64,
    moisture_extinction: f64,
    heat_content: f64,
    wind_adjustment: f64,
    canopy_base_height_m: f64,
    canopy_bulk_density: f64,
    spotting_propensity: f64,
}

#[derive(FromPyObject)]
struct Weather {
    temperature: f64,
    humidity: f64,
    wind_speed: f64,
    precipitation: f64,
}

struct Hour {
    wind: f64,
    rain: f64,
    fine: f64,
    live: f64,
    haines: u8,
    erc: f64,
}

impl Weather {
    fn hour(&self, elevation: f64, days: f64, month: f64, fine_override: Option<f64>) -> Hour {
        let tc = self.temperature;
        let tf = tc * 9.0 / 5.0 + 32.0;
        let rh = self.humidity.clamp(1.0, 100.0);

        // Simard equilibrium moisture, multi-day drying and rain response.
        let emc = if rh < 10.0 {
            0.03229 + 0.281073 * rh - 0.000578 * rh * tf
        } else if rh <= 50.0 {
            2.22749 + 0.160107 * rh - 0.01478 * tf
        } else {
            21.0606 + 0.005565 * rh.powi(2) - 0.00035 * rh * tf - 0.483199 * rh
        }
        .clamp(1.5, 32.0);
        let decay = (-days / 18.0).exp();
        let one = (emc * (0.92 + 0.08 * decay)).clamp(2.0, 35.0);
        let ten = (one + 1.5 + 8.0 * decay).clamp(3.0, 35.0);
        let hundred = (ten + 2.0 + 12.0 * (-days / 55.0).exp()).clamp(5.0, 35.0);
        let boost = if self.precipitation > 0.2 {
            (self.precipitation * 4.0).min(20.0)
        } else {
            0.0
        };
        let fine = fine_override.unwrap_or_else(|| rounded((one + boost).min(35.0), 100.0));
        let long = rounded((hundred + 0.25 * boost).min(35.0), 100.0);
        let seasonal = 92.0 + 30.0 * (2.0 * PI * (month - 4.2) / 12.0).cos();
        let live = rounded((seasonal - (days * 0.2).min(35.0)).clamp(50.0, 140.0), 10.0);

        // ERC proxy and Haines with the Python spread model's default 7.5 C/km lapse.
        let erc = 115.0
            * (0.40 * ((24.0 - long) / 18.0).clamp(0.0, 1.0)
                + 0.25 * ((125.0 - live) / 70.0).clamp(0.0, 1.0)
                + 0.20 * ((18.0 - fine) / 15.0).clamp(0.0, 1.0)
                + 0.15 * (days / 120.0).min(1.0));
        let gamma = (rh / 100.0).ln() + 17.625 * tc / (243.04 + tc);
        let depression = tc - 243.04 * gamma / (17.625 - gamma);
        let stability = if tc >= 36.0 && elevation >= 400.0 {
            3
        } else {
            2
        };
        let dryness = if depression >= 18.0 {
            3
        } else if depression >= 11.0 {
            2
        } else {
            1
        };
        Hour {
            wind: self.wind_speed,
            rain: self.precipitation,
            fine,
            live,
            haines: stability + dryness,
            erc: rounded(erc.clamp(0.0, 125.0), 10.0),
        }
    }
}

/// Terms independent of hourly weather. SI fuel inputs are converted to
/// Rothermel's working units of pounds, feet, BTU and minutes.
struct Bed {
    fuel: Fuel,
    dead_heat: f64,
    live_heat: f64,
    dead_sink: f64,
    live_sink: f64,
    density: f64,
    weight_ratio: f64,
    gamma: f64,
    xi: f64,
    wind_c: f64,
    wind_b: f64,
    wind_packing: f64,
    slope_factor: f64,
    residence: f64,
    landscape: f64,
}

impl Bed {
    fn new(fuel: Fuel, slope: f64, multiplier: f64) -> Self {
        let dead = (fuel.fuel_load_1hr + 0.35 * fuel.fuel_load_10hr)
            * multiplier.clamp(0.6, 1.8)
            * 0.204816;
        let live = fuel.fuel_load_live * 0.204816;
        let sd = fuel.sav_ratio * 0.3048;
        let sl = fuel.sav_live * 0.3048;
        let dead_area = dead * sd / 32.0;
        let live_area = live * sl / 32.0;
        let total = (dead_area + live_area).max(1e-6);
        let sigma = dead_area / total * sd + live_area / total * sl;
        let density = (dead + live) / (fuel.fuel_bed_depth * 3.28084).max(0.05);
        let beta = density / 32.0;
        let packing = (beta / (3.348 * sigma.powf(-0.8189))).max(0.01);
        let sigma15 = sigma.powf(1.5);
        let gamma_max = sigma15 / (495.0 + 0.0594 * sigma15);
        let exponent = 133.0 * sigma.powf(-0.7913);
        let heat = fuel.heat_content * 0.429923;
        let landscape = match fuel.code.as_str() {
            "GR2" => 0.44,
            "TU1" => 0.10,
            "SH1" => 0.12,
            "GR1" => 0.18,
            _ => 0.11,
        };
        Self {
            fuel,
            dead_heat: dead * (1.0 - 0.0555) * heat,
            live_heat: live * (1.0 - 0.0555) * heat,
            dead_sink: dead_area / total * (-138.0 / sd).exp(),
            live_sink: live_area / total * (-138.0 / sl).exp(),
            density,
            weight_ratio: dead * (-138.0 / sd).exp() / (live * (-500.0 / sl).exp()).max(1e-4),
            gamma: gamma_max * packing.powf(exponent) * (exponent * (1.0 - packing)).exp(),
            xi: ((0.792 + 0.681 * sigma.sqrt()) * (beta + 0.1)).exp() / (192.0 + 0.2595 * sigma),
            wind_c: 7.47 * (-0.133 * sigma.powf(0.55)).exp(),
            wind_b: 0.02526 * sigma.powf(0.54),
            wind_packing: packing.powf(-0.715 * (-3.59e-4 * sigma).exp()),
            slope_factor: 5.275
                * beta.powf(-0.3)
                * slope.clamp(0.0, 55.0).to_radians().tan().powi(2),
            residence: 384.0 / sigma,
            landscape,
        }
    }

    fn rates(&self, hour: &Hour) -> Rates {
        let fuel = &self.fuel;
        let dead = (hour.fine / 100.0).max(0.02);
        let live = (hour.live / 100.0).max(0.30);
        let extinction = fuel.moisture_extinction;
        let live_extinction =
            (2.9 * self.weight_ratio * (1.0 - dead / extinction) - 0.226).max(extinction);
        let damping = |x: f64| {
            let r = x.min(1.0);
            (1.0 - 2.59 * r + 5.11 * r.powi(2) - 3.52 * r.powf(3.0)).max(0.0)
        };
        let mineral = (0.174 * 0.01_f64.powf(-0.19)).min(1.0);
        let reaction = self.gamma
            * (self.dead_heat * damping(dead / extinction) * mineral
                + self.live_heat * damping(live / live_extinction.max(0.30)) * mineral);
        let midflame = hour.wind * fuel.wind_adjustment;
        let speed = (midflame * 196.8504).min(0.9 * reaction + 150.0);
        let wind_factor = self.wind_c * speed.max(0.0).powf(self.wind_b) * self.wind_packing;
        let sink = self.density
            * (self.dead_sink * (250.0 + 1116.0 * dead) + self.live_sink * (250.0 + 1116.0 * live));
        let mut feet_min =
            reaction * self.xi * (1.0 + wind_factor + self.slope_factor) / sink.max(1e-4);
        if hour.rain >= 0.5 {
            feet_min *= (1.0 - hour.rain / 6.0).max(0.04);
        }
        let mut head = (feet_min * 0.00508).max(0.0) * self.landscape;
        let mut intensity = (reaction * self.residence * feet_min / 60.0 * 3.4613).max(0.0);

        // Van Wagner crown initiation and Cruz crown spread.
        let mut crown = Crown::Surface;
        let density = fuel.canopy_bulk_density;
        let foliar = (hour.live * 1.15).clamp(75.0, 130.0);
        let threshold = (0.01 * fuel.canopy_base_height_m * (460.0 + 25.9 * foliar)).powf(1.5);
        if fuel.canopy_base_height_m > 0.0
            && density > 0.0
            && hour.rain < 0.5
            && intensity >= threshold
            && hour.fine <= 8.5
            && hour.wind >= 4.5
        {
            let crown_min = 11.02
                * (hour.wind * 3.6).max(1.0).powf(0.90)
                * density.powf(0.19)
                * (-0.17 * hour.fine.max(2.5)).exp();
            let crown_rate = (crown_min / 60.0 * 0.17).min(1.6);
            if crown_rate >= 3.0 / density / 60.0 * 0.17 && hour.wind >= 12.0 && hour.fine <= 7.0 {
                crown = Crown::Active;
                head = head.max(crown_rate);
                intensity += 19000.0 * 0.9 * head;
            } else {
                crown = Crown::Passive;
                let fraction =
                    ((intensity - threshold) / (threshold * 2.5).max(1200.0)).clamp(0.1, 0.5);
                head += fraction * (crown_rate - head).max(0.0);
                intensity *= 1.0 + 0.5 * fraction;
            }
        }
        let pyrocb = hour.haines >= 6 && hour.erc >= 85.0 && intensity >= 6000.0 && hour.rain < 0.1;
        if pyrocb && crown != Crown::Active {
            head *= 1.18;
        }

        let flame = 0.0775 * intensity.powf(0.46);
        let mut spotting = 0.0;
        if flame >= 1.8 && hour.wind >= 7.5 && hour.fine <= 9.0 && hour.rain < 0.2 {
            let ignition = ((10.0 - hour.fine) / 7.5).clamp(0.0, 1.0);
            spotting = (0.0085
                * fuel.spotting_propensity
                * hour.wind.powf(1.35)
                * flame.sqrt()
                * ignition)
                .min(5.0);
            head *= 1.0 + (0.18 * spotting * ignition).min(0.45);
        }
        let aspect = (0.936 * (0.2566 * midflame).exp() + 0.461 * (-0.1548 * midflame).exp()
            - 0.397)
            .clamp(1.0, 8.0);
        Rates {
            head: head.clamp(0.0, 2.4),
            aspect,
            intensity,
            flame,
            spotting,
            crown,
            pyrocb,
        }
    }
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
enum Crown {
    Surface,
    Passive,
    Active,
}

struct Rates {
    head: f64,
    aspect: f64,
    intensity: f64,
    flame: f64,
    spotting: f64,
    crown: Crown,
    pyrocb: bool,
}

#[derive(FromPyObject)]
#[pyo3(from_item_all)]
struct Run {
    fuel: Fuel,
    hourly: Vec<Weather>,
    elevation_m: f64,
    slope_deg: f64,
    days_since_rain: f64,
    month: f64,
    dead_fuel_multiplier: f64,
    wui_barrier_fraction: f64,
}

#[derive(IntoPyObject)]
struct Growth {
    hours_simulated: usize,
    head_distance_km: f64,
    flank_distance_km: f64,
    predicted_area_acres: f64,
    peak_spread_rate_ms: f64,
    peak_byram_intensity_kw_m: f64,
    peak_flame_length_m: f64,
    peak_spotting_km: f64,
    peak_haines_index: u8,
    peak_erc_index: f64,
    pyrocb_potential: bool,
    crown_fire_regime: &'static str,
}

impl Run {
    fn integrate(self, drag: f64) -> Growth {
        let bed = Bed::new(self.fuel, self.slope_deg, self.dead_fuel_multiplier);
        let hours = self.hourly.len();
        let (mut head, mut back, mut flank) = (0.0, 0.0, 0.0);
        let (mut rate, mut intensity, mut flame, mut spotting) =
            (0.0_f64, 0.0_f64, 0.0_f64, 0.0_f64);
        let (mut haines, mut erc, mut pyrocb, mut crown) = (2, 0.0_f64, false, Crown::Surface);
        for (i, weather) in self.hourly.iter().enumerate() {
            let hour = weather.hour(self.elevation_m, self.days_since_rain, self.month, None);
            let step = bed.rates(&hour);
            let ecc = (1.0 - 1.0 / step.aspect.powi(2)).max(0.0).sqrt();
            let backing = step.head * ((1.0 - ecc) / (1.0 + ecc));
            let side = 0.5 * (step.head + backing) / step.aspect;
            let factor = (1.0 - drag * (i as f64 / hours as f64)).max(0.35);
            head += rounded(step.head * 3600.0, 10.0) * factor;
            back += rounded(backing * 3600.0, 10.0) * factor;
            flank += rounded(side * 3600.0, 10.0) * factor;
            rate = rate.max(rounded(step.head, 10000.0));
            intensity = intensity.max(step.intensity);
            flame = flame.max(step.flame);
            spotting = spotting.max(step.spotting);
            haines = haines.max(hour.haines);
            erc = erc.max(hour.erc);
            pyrocb |= step.pyrocb;
            crown = crown.max(step.crown);
        }
        let fraction = (1.0 - self.wui_barrier_fraction).clamp(0.25, 1.0);
        let area = PI * (0.5 * (head + back)) * flank * fraction;
        Growth {
            hours_simulated: hours,
            head_distance_km: rounded(head / 1000.0, 100.0),
            flank_distance_km: rounded(flank / 1000.0, 100.0),
            predicted_area_acres: rounded(area / 4046.8564, 10.0),
            peak_spread_rate_ms: rounded(rate, 1000.0),
            peak_byram_intensity_kw_m: rounded(intensity, 10.0),
            peak_flame_length_m: rounded(flame, 100.0),
            peak_spotting_km: rounded(spotting, 100.0),
            peak_haines_index: haines,
            peak_erc_index: erc,
            pyrocb_potential: pyrocb,
            crown_fire_regime: match crown {
                Crown::Surface => "surface",
                Crown::Passive => "passive_crown",
                Crown::Active => "active_crown",
            },
        }
    }
}

/// Independent chronological runs in, growth summaries in the same order out.
#[pyfunction]
fn history_spread(py: Python<'_>, runs: Vec<Run>, containment_drag: f64) -> Vec<Growth> {
    py.allow_threads(|| {
        runs.into_par_iter()
            .map(|run| run.integrate(containment_drag))
            .collect()
    })
}

type GridInput = (f64, f64, f64, f64, f64, f64);

/// Flat terrain rates for an ordered list of (temperature, humidity, wind speed,
/// direction, precipitation, fine moisture) rows and ordered fuel models.
#[pyfunction]
fn spread_rates(
    py: Python<'_>,
    fuels: Vec<Fuel>,
    elevation: f64,
    weather: Vec<GridInput>,
) -> Vec<Vec<SpreadRow>> {
    py.allow_threads(|| {
        let beds: Vec<_> = fuels.into_iter().map(|f| Bed::new(f, 0.0, 1.0)).collect();
        weather
            .into_par_iter()
            .map(
                |(temperature, humidity, wind_speed, direction, precipitation, fine)| {
                    let conditions = Weather {
                        temperature,
                        humidity,
                        wind_speed,
                        precipitation,
                    };
                    let hour = conditions.hour(elevation, 21.0, 9.0, Some(fine));
                    let heading = rounded((direction + 180.0).rem_euclid(360.0), 10.0);
                    beds.iter()
                        .map(|bed| {
                            let step = bed.rates(&hour);
                            (
                                rounded(step.head, 10000.0),
                                rounded(step.aspect, 100.0),
                                heading,
                                rounded(step.intensity, 10.0),
                                rounded(step.flame, 100.0),
                                1000.0 * rounded(step.spotting, 100.0),
                            )
                        })
                        .collect()
                },
            )
            .collect()
    })
}

pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(history_spread, m)?)?;
    m.add_function(wrap_pyfunction!(spread_rates, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nearest_decimal_preserves_binary_halfway_residual() {
        assert_eq!(rounded(2.675, 100.0), 2.67);
        assert_eq!(rounded(0.15, 10.0), 0.1);
        assert_eq!(rounded(0.35, 10.0), 0.3);
        assert_eq!(rounded(0.45, 10.0), 0.5);
        assert_eq!(rounded(1.25, 10.0), 1.2);
        assert_eq!(rounded(1.75, 10.0), 1.8);
    }
}
