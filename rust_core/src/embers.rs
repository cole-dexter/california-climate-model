//! Midpoint advection on center-sampled grids. Native endian f64, row-major.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

struct Flow {
    wind: Vec<(f64, f64)>,
    n: usize,
    cell: f64,
    step: f64,
}

impl Flow {
    fn sample(&self, row: f64, col: f64, sine: f64, cosine: f64) -> (f64, f64) {
        let row = row.clamp(0., (self.n - 1) as f64);
        let col = col.clamp(0., (self.n - 1) as f64);
        let i = (row as usize).min(self.n - 2);
        let j = (col as usize).min(self.n - 2);
        let (u, v) = (row - i as f64, col - j as f64);
        let k = i * self.n + j;
        let [tl, tr, bl, br] = [k, k + 1, k + self.n, k + self.n + 1].map(|p| self.wind[p]);
        let mix = |a, b, c, d| (1. - u) * ((1. - v) * a + v * b) + u * ((1. - v) * c + v * d);
        let (x, y) = (mix(tl.0, tr.0, bl.0, br.0), mix(tl.1, tr.1, bl.1, br.1));
        (0.8 * (sine * x + cosine * y), 0.8 * (cosine * x - sine * y))
    }

    fn trace(&self, flight: [f64; 5]) -> (f64, f64, f64) {
        let [mut row, mut col, mut seconds, angle, mut remaining] = flight;
        let (sine, cosine) = angle.sin_cos();
        let inside = -0.5..self.n as f64 - 0.5;
        while seconds > 0. && remaining > 0. {
            let dt = self.step.min(seconds);
            let (dy, dx) = self.sample(row, col, sine, cosine);
            let (dy, dx) = self.sample(
                row + dy * dt / (2. * self.cell),
                col + dx * dt / (2. * self.cell),
                sine,
                cosine,
            );
            let speed = dy.hypot(dx);
            if speed == 0. {
                break;
            }
            let distance = remaining.min(dt * speed);
            row += dy * distance / (speed * self.cell);
            col += dx * distance / (speed * self.cell);
            remaining -= distance;
            seconds -= dt;
            if !inside.contains(&row) || !inside.contains(&col) {
                break;
            }
        }
        (row, col, remaining)
    }
}

#[pyfunction]
pub fn trace_embers(
    py: Python<'_>,
    east: &[u8],
    south: &[u8],
    n: usize,
    cell: f64,
    flights: Vec<[f64; 5]>,
) -> PyResult<Vec<(f64, f64, f64)>> {
    let inside = -0.5..n as f64 - 0.5;
    if !(3..=201).contains(&n)
        || !(30.0..=1000.0).contains(&cell)
        || east.len() != n * n * 8
        || south.len() != east.len()
        || !(1..=4096).contains(&flights.len())
        || flights.iter().any(|p| {
            !inside.contains(&p[0])
                || !inside.contains(&p[1])
                || !(0.0..=480.0).contains(&p[2])
                || !p[3].is_finite()
                || !(0.0..=8000.0).contains(&p[4])
        })
    {
        return Err(PyValueError::new_err("Invalid ember field or flight"));
    }
    let decode = |s: &[u8]| f64::from_ne_bytes(s.try_into().unwrap());
    let wind: Vec<_> = east
        .chunks_exact(8)
        .map(decode)
        .zip(south.chunks_exact(8).map(decode))
        .collect();
    let mut max_speed: f64 = 0.;
    for &(x, y) in &wind {
        let speed = x.hypot(y);
        if !(0.0..=300.0).contains(&speed) {
            return Err(PyValueError::new_err("Invalid wind"));
        }
        max_speed = max_speed.max(speed);
    }
    let flow = Flow {
        wind,
        n,
        cell,
        step: (0.5 * cell / (0.8 * max_speed).max(0.01)).min(15.),
    };
    Ok(py.allow_threads(move || {
        if flights.len() < 64 {
            flights.into_iter().map(|v| flow.trace(v)).collect()
        } else {
            flights.into_par_iter().map(|v| flow.trace(v)).collect()
        }
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flight_stops_at_budget_and_domain_exit() {
        let flow = Flow {
            n: 11,
            cell: 100.,
            step: 5.,
            wind: vec![(5., 0.); 121],
        };
        let (i, j, left) = flow.trace([5., 5., 200., 0., 100.]);
        assert_eq!((i, left), (5., 0.));
        assert!((j - 6.).abs() < 1e-12);
        let (i, j, left) = flow.trace([5., 5., 200., 0., 8000.]);
        assert_eq!(i, 5.);
        assert!((10.5..10.71).contains(&j));
        assert!(left > 7400.);
    }
}
