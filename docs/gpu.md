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
