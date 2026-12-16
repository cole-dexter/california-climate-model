//! Monotone, first-order Hamilton–Jacobi update on a square lattice.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyfunction]
pub fn advance_front(
    py: Python<'_>,
    mut phi: Vec<f64>,
    rate: Vec<f64>,
    x: Vec<f64>,
    y: Vec<f64>,
    n: usize,
    dt: f64,
    steps: usize,
) -> PyResult<Vec<f64>> {
    if !(3..=1025).contains(&n)
        || !(1..=2048).contains(&steps)
        || !dt.is_finite()
        || dt <= 0.0
        || [&phi, &rate, &x, &y]
            .iter()
            .any(|a| a.len() != n * n || a.iter().any(|v| !v.is_finite()))
        || (0..n * n).any(|k| rate[k] < 0.0 || dt * (2.0 * rate[k] + x[k].abs() + y[k].abs()) > 1.0)
    {
        return Err(PyValueError::new_err("Invalid grid or unstable front step"));
    }
    Ok(py.allow_threads(move || {
        integrate(&mut phi, &rate, &x, &y, n, dt, steps);
        phi
    }))
}

fn integrate(
    phi: &mut Vec<f64>,
    rate: &[f64],
    x: &[f64],
    y: &[f64],
    n: usize,
    dt: f64,
    steps: usize,
) {
    let mut next = phi.to_vec();
    for _ in 0..steps {
        for k in 0..n * n {
            let p = phi[k];
            let l = if k % n == 0 { 0.0 } else { p - phi[k - 1] };
            let r = if k % n == n - 1 { 0.0 } else { p - phi[k + 1] };
            let u = if k < n { 0.0 } else { p - phi[k - n] };
            let d = if k + n >= n * n { 0.0 } else { p - phi[k + n] };
            let grad = (l.max(r).max(0.).powi(2) + u.max(d).max(0.).powi(2)).sqrt();
            let drift =
                x[k].max(0.) * l + x[k].min(0.) * (-r) + y[k].max(0.) * u + y[k].min(0.) * (-d);
            next[k] = p - dt * (rate[k] * grad + drift.max(0.));
        }
        std::mem::swap(phi, &mut next);
    }
}

/// Native-endian f64 buffers avoid converting every cell to a Python object.
#[pyfunction]
pub fn advance_batch<'py>(
    py: Python<'py>,
    a: &[u8],
    b: &[u8],
    c: &[u8],
    d: &[u8],
    n: usize,
    dt: f64,
    steps: usize,
) -> PyResult<Bound<'py, pyo3::types::PyBytes>> {
    use rayon::prelude::*;
    let fields = [a, b, c, d];
    if !(3..=1025).contains(&n)
        || !(1..=2048).contains(&steps)
        || !dt.is_finite()
        || dt <= 0.0
        || fields[0].is_empty()
        || fields[0].len() % (n * n * 8) != 0
        || fields.iter().any(|a| a.len() != fields[0].len())
    {
        return Err(PyValueError::new_err("Invalid batch shape or time step"));
    }
    let stride = n * n * 8;
    let mut out = vec![0u8; fields[0].len()];
    let ok = py.allow_threads(|| {
        out.par_chunks_mut(stride).enumerate().all(|(i, dst)| {
            let decode = |k: usize| {
                fields[k][i * stride..(i + 1) * stride]
                    .chunks_exact(8)
                    .map(|b| f64::from_ne_bytes(b.try_into().unwrap()))
                    .collect::<Vec<_>>()
            };
            let [mut phi, rate, x, y] = [0, 1, 2, 3].map(decode);
            if (0..n * n).any(|k| {
                !phi[k].is_finite()
                    || !rate[k].is_finite()
                    || rate[k] < 0.0
                    || !x[k].is_finite()
                    || !y[k].is_finite()
                    || dt * (2.0 * rate[k] + x[k].abs() + y[k].abs()) > 1.0
            }) {
                return false;
            }
            integrate(&mut phi, &rate, &x, &y, n, dt, steps);
            for (chunk, v) in dst.chunks_exact_mut(8).zip(phi) {
                chunk.copy_from_slice(&v.to_ne_bytes());
            }
            true
        })
    });
    if !ok {
        return Err(PyValueError::new_err("Invalid or unstable front batch"));
    }
    Ok(pyo3::types::PyBytes::new(py, &out))
}

/// A convex polygon of 16 velocities on the local ellipse plus rest.
/// Field order is phi, center x/y, major x/y, minor x/y.
#[pyfunction]
pub fn advance_ellipse<'py>(
    py: Python<'py>,
    data: &[u8],
    n: usize,
    dt: f64,
    steps: usize,
) -> PyResult<Bound<'py, pyo3::types::PyBytes>> {
    if !(3..=201).contains(&n)
        || !(1..=2048).contains(&steps)
        || !dt.is_finite()
        || dt <= 0.
        || data.len() != 7 * n * n * 8
    {
        return Err(PyValueError::new_err("Invalid ellipse fields"));
    }
    let fields = data.chunks_exact(n * n * 8).collect::<Vec<_>>();
    let out = py
        .allow_threads(|| {
            let mut phi = Vec::with_capacity(n * n);
            let mut directions = Vec::with_capacity(n * n);
            let angles: [(f64, f64); 16] =
                std::array::from_fn(|k| (k as f64 * std::f64::consts::PI / 8.).sin_cos());
            for i in 0..n * n {
                let [p, cx, cy, ax, ay, bx, by] = std::array::from_fn(|k| {
                    f64::from_ne_bytes(fields[k][8 * i..8 * i + 8].try_into().unwrap())
                });
                let bound = cx.abs() + cy.abs() + ax.hypot(bx) + ay.hypot(by);
                if !p.is_finite() || !bound.is_finite() || dt * bound > 1. {
                    return None;
                }
                phi.push(p);
                directions.push(angles.map(|(v, u)| {
                    let (x, y) = (cx + u * ax + v * bx, cy + u * ay + v * by);
                    [x.max(0.), (-x).max(0.), y.max(0.), (-y).max(0.)]
                }));
            }
            let mut next = phi.clone();
            for _ in 0..steps {
                for k in 0..n * n {
                    let p = phi[k];
                    let l = if k % n == 0 { 0. } else { p - phi[k - 1] };
                    let r = if k % n == n - 1 { 0. } else { p - phi[k + 1] };
                    let u = if k < n { 0. } else { p - phi[k - n] };
                    let d = if k + n >= n * n { 0. } else { p - phi[k + n] };
                    let mut best: f64 = 0.;
                    if l > 0. || r > 0. || u > 0. || d > 0. {
                        for [a, b, c, e] in directions[k] {
                            best = best.max(a * l + b * r + c * u + e * d);
                        }
                    }
                    next[k] = p - dt * best;
                }
                std::mem::swap(&mut phi, &mut next);
            }
            Some(
                phi.into_iter()
                    .flat_map(f64::to_ne_bytes)
                    .collect::<Vec<_>>(),
            )
        })
        .ok_or_else(|| PyValueError::new_err("Unstable or nonfinite front step"))?;
    Ok(pyo3::types::PyBytes::new(py, &out))
}
