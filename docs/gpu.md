# Optional CUDA benchmark

Run `python -m scripts.benchmark_gpu` from the repository root. NumPy is sufficient for the CPU measurement. For an actual GPU comparison, run it on a CUDA host with a compatible driver and [CuPy installation](https://docs.cupy.dev/en/stable/install.html). Missing CuPy, unavailable CUDA drivers or no visible devices produce a CPU result, a skip reason and null GPU metrics. Use `--cpu-only` to bypass device detection.

The benchmark evaluates one stage of a Monte Carlo workload. It reduces binary burn masks into the member count and burn probability per cell, plus the burned cell count per member. The default input has four independent batches of 512 masks, each 121 × 121 cells. NumPy generates reproducible synthetic zeros and ones with seed 42. They are an arithmetic test with no fire behavior interpretation.

```sh
python -m scripts.benchmark_gpu --batches 1 --members 48 --side 57 --repeats 9
python -m scripts.benchmark_gpu --batches 8 --members 1024 --side 121 --repeats 9
python -m pytest tests/test_gpu_benchmark.py
```

Each backend gets one untimed warmup. The reported durations are median wall-clock milliseconds over the requested repeats. Timed CUDA work includes transferring the input to the device, reducing it, transferring all three outputs back to the host and synchronizing the stream. Input generation, warmup and parity checks are outside the timing. The script checks integer outputs exactly and float32 probabilities with relative tolerance 0.000001. Any mismatch raises an assertion.

The ratio `numpy_over_cuda` divides the NumPy duration by the CUDA duration. Values above one favor CUDA for this operation on this host. Fire propagation, member generation and contour construction are outside the experiment. The production Rust and Python engines already aggregate masks internally, so an isolated reduction result cannot predict end-to-end speed or justify a runtime change. No GPU dependency is added to the application.

## Front transport and solver benchmarks

```sh
python -m scripts.benchmark_front --suite --repeats 9
python -m scripts.benchmark_front --suite --require-gpu --repeats 9
RAYON_NUM_THREADS=4 python -m scripts.benchmark_paths --repeats 9
RAYON_NUM_THREADS=4 python -m scripts.benchmark_paths --scenario --repeats 7
```

The first two commands exercise a 900-second drift and expansion update with synthetic rates and velocities, using seed 42. The suite covers 1 and 5 members on 65² grids, 32 and 128 on 121², and 64 on 201². Each backend receives one warmup. JSON reports individual samples, medians, maximum absolute error and runtime versions. Rust requires the rebuilt optional extension. CUDA uses either CuPy array operations or a fused double-precision kernel with one thread per cell. Timings include input conversions, device transfers and synchronization. Both paths must match NumPy to absolute and relative tolerance 1e-9. Use `--require-gpu` when a skipped GPU measurement should fail the run. Compare backends within the same host and problem size.

The paths benchmark measures elliptical transport and wind-following particles on CPU. The scenario option runs the full local solver for six hours, five seeds and a synthetic 65² tile, checking arrival times and spot counts. It excludes file loading, HTTP and rendering. The GPU kernel covers fixed-rate transport only. CUDA is optional and the web application never allocates a GPU.
