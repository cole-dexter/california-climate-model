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
        let mut next = phi.clone();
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
            std::mem::swap(&mut phi, &mut next);
        }
        phi
    }))
}
