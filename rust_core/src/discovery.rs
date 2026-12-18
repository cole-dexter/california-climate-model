//! Numeric tree ensembles for location forecasts. Input rows are native-endian
//! f64. Never reorder tree additions, including in the parallel path.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::pybacked::PyBackedBytes;
use rayon::prelude::*;

type Node = (i32, f64, usize, usize);

#[pyclass(frozen)]
pub struct DiscoveryForest {
    trees: Vec<Vec<Node>>,
    columns: usize,
}

impl DiscoveryForest {
    fn valid(tree: &[Node], columns: usize) -> bool {
        (1..=255).contains(&tree.len())
            && tree.iter().enumerate().all(|(i, &(f, v, l, r))| {
                v.is_finite()
                    && ((f == -1 && l == 0 && r == 0)
                        || ((0..columns as i32).contains(&f)
                            && i < l
                            && i < r
                            && l < tree.len()
                            && r < tree.len()))
            })
    }

    fn row(&self, data: &[u8]) -> Option<f64> {
        let mut input = [0.; 64];
        for (i, word) in data.chunks_exact(8).enumerate() {
            let value = f64::from_ne_bytes(word.try_into().ok()?);
            if !value.is_finite() {
                return None;
            }
            input[i] = value;
        }
        let mut prediction = 0.;
        for tree in &self.trees {
            let mut idx = 0;
            loop {
                let (feature, value, yes, no) = tree[idx];
                if feature < 0 {
                    prediction += value;
                    break;
                }
                idx = if input[feature as usize] <= value {
                    yes
                } else {
                    no
                };
            }
        }
        prediction.is_finite().then_some(prediction)
    }
}

#[pymethods]
impl DiscoveryForest {
    #[new]
    fn new(trees: Vec<Vec<Node>>, columns: usize) -> PyResult<Self> {
        if !(1..=64).contains(&columns)
            || !(1..=512).contains(&trees.len())
            || !trees.iter().all(|tree| Self::valid(tree, columns))
        {
            return Err(PyValueError::new_err("Invalid discovery forest"));
        }
        Ok(Self { trees, columns })
    }

    fn predict(&self, py: Python<'_>, data: PyBackedBytes) -> PyResult<Vec<f64>> {
        let stride = 8 * self.columns;
        if data.len() % stride != 0 || data.len() / stride > 262_144 {
            return Err(PyValueError::new_err("Invalid discovery batch"));
        }
        let output: Option<Vec<f64>> = py.allow_threads(|| {
            if data.len() / stride < 256 {
                data.chunks_exact(stride).map(|row| self.row(row)).collect()
            } else {
                data.par_chunks_exact(stride)
                    .map(|row| self.row(row))
                    .collect()
            }
        });
        output.ok_or_else(|| PyValueError::new_err("Non-finite discovery input or output"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn increasing_edges_prevent_cycles_and_overreads() {
        assert!(!DiscoveryForest::valid(&[(0, 1., 0, 0)], 1));
        assert!(!DiscoveryForest::valid(&[(0, 1., 1, 1)], 1));
        assert!(!DiscoveryForest::valid(&[(-1, f64::INFINITY, 0, 0)], 1));
        assert!(!DiscoveryForest::valid(&[(1, 0., 1, 1), (-1, 0., 0, 0)], 1));
    }

    #[test]
    fn split_equality_goes_left_and_leaves_add_in_order() {
        let tree = vec![(0, 2.5, 1, 2), (-1, 1., 0, 0), (-1, -1., 0, 0)];
        assert!(DiscoveryForest::valid(&tree, 1));
        let model = DiscoveryForest {
            columns: 1,
            trees: vec![tree, vec![(-1, 0.5, 0, 0)]],
        };
        assert_eq!(model.row(&2.5f64.to_ne_bytes()), Some(1.5));
        assert_eq!(model.row(&3.0f64.to_ne_bytes()), Some(-0.5));
        assert_eq!(model.row(&f64::NAN.to_ne_bytes()), None);
    }
}
