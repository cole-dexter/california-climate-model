# What the historical fire benchmark measures

The archive contains **30 large fire cases and two control scenarios** from 2003–2025. The exercise asks how an hourly ellipse model reproduces the acreage stored for a 12, 18 or 24 hour run. Each ignition is already known. The sample cannot measure ignition probability, false alarms on quiet days, grid spread or the performance of official warnings.

## Comparable experiments

The ellipse now uses the semi-major axis, half the sum of head and backing distances, divided by length-to-breadth ratio to determine half-width. The former calculation used the head distance alone and could nearly double area. The geometric correction has mixed effects. Under the original profiles, pre-2020 median factor error increases from 1.18× to 1.68× and 2020–2025 error decreases from 1.78× to 1.15×. The hourly model sums advances along fixed axes. It does not reconstruct a changing perimeter as wind turns.

| Weather and geometry | Fires | Median factor error | Mean absolute error in acres | Log₁₀ R² |
|---|---:|---:|---:|---:|
| Original profiles and v2.4 geometry | 30 | 1.62× | 30,284 | 0.363 |
| Original profiles and corrected geometry | 30 | 1.32× | 13,708 | 0.675 |
| Airport observations and corrected geometry | 30 | 9.96× | 44,997 | −16.783 |
| Archived HRRR forecasts | 6 | 5.41× | 32,565 | −3.728 |
| Airport observations over the same six windows | 6 | 6.05× | 33,522 | −4.107 |

**All 30 station-driven estimates fell below the stored targets.** Eleven station windows have documented start times and 19 use date-only windows. Their median errors are 6.68× and 10.95× respectively. The two controls use synthetic profiles. Across the 30 fires, exact risk-tier agreement is 46.7%. Choosing Extreme every time gives 80.0%.

The primary result uses complete archived station series when available. Each missing series is explicitly labeled as a synthetic profile. Weather stations can be tens of kilometers from the fire. The tier and critical-weather flag are supplied scenario labels. The model selects the peak weather index input retrospectively using vapor pressure deficit and wind. Rainfall is summed through that peak over the available window, up to 24 hours. Initial dry days, slope, vegetation, fuel load and urban barriers remain scenario assumptions. They can contain information unavailable at prediction time.

Forecast pairs require identical valid hours and documented issuance before or at the start. See [weather archive methods](historical-weather.md). Matching forecast weather to an ignition does not establish that the other inputs could have been forecast or that the target is timed correctly.

## Target timing

The [CAL FIRE checks](../data/benchmark_timing.csv) include the listed incident start, nominal end and links to the agency updates immediately before and after it. Times are Pacific with UTC offsets. Four stored acreages exceed both adjacent reports. For example, Park has a stored 24-hour target of 125,000 acres, while both neighboring updates report 45,550 acres. Two incident dates differ from the archive. Corral is the only stored target between the neighboring reports on a matching date. The other 23 fires have no paired acreage check.

An update may lag field measurements or repeat an earlier estimate. The reports bracket the **time** of interest. They cannot establish exact acreage at that instant. The benchmark retains every stored target and labels the evidence in each row. In the API, `observed_acres` means the stored comparison target.

## Rolling calibration and uncertainty

For each year from 2020 onward, use only fires from **strictly earlier years with the same weather source**. Exclude date mismatches, acreage conflicts and controls from fitting. Retain conflicting targets in the evaluation and provide a separate sensitivity calculation excluding them.

| Method on the same 19 fires from 2020–2025 | Median factor error | Mean absolute error in acres |
|---|---:|---:|
| Raw simulation | 7.11× | 44,022 |
| Prior log-bias adjustment | 3.80× | 98,484 |
| Prior median acreage | 2.06× | 29,479 |
| Prior median for the same run duration | 2.25× | 31,479 |

The prior median beats the adjustment on both measures. The nominal central 80% interval covered 19 of 19 targets, with **median width 365,697 acres**. That width limits its usefulness.

For positive raw prediction P and stored target T, factor error is the larger of P/T and T/P. Geometric ratio is the exponential of mean log(P/T). Log R² measures squared log errors relative to variation around the group mean log target. Negative values mean the group mean would have lower squared log error. Scores use a one-acre floor on simulated area. Correlations and R² are omitted for samples smaller than three or when undefined.

The experimental adjustment multiplies P by exp(median(log(T/P))) from eligible prior cases. Intervals use ordered prior log(T/P) residuals. With n previous fires, take rank floor((n+1)/10) from either end, exponentiate each endpoint and multiply by P. Fewer than nine observations yield no finite interval. These selected, correlated incidents cannot establish an 80% guarantee for future fires. The adjustment remains a diagnostic. No global multiplier is fitted or applied to live simulations.

## Reproduce offline

From the repository root with development requirements installed, run the following commands.

```sh
python -m pytest tests/test_backtest_accuracy.py tests/test_fire_benchmarks.py tests/test_fire_risk.py
python -m src.cli backtest
```

With the API running, save a complete machine-readable report using the command below.

```sh
curl -fsS http://localhost:8000/api/v1/fire-risk/backtest -o backtest.json
```

- `summary`, `risk_confusion_matrix` and the original 2020 split in `temporal_comparison` include controls for compatibility. Use `fire_summary`, `fire_risk_confusion_matrix` and `control_summary` for separate results.
- `weather_comparison` reports matched subsets. `calibration` compares prior-year adjustments and baselines. `profile_fire_summary` and `profile_calibration` apply the corrected ellipse to the original profiles.
- `legacy_v24` uses [frozen outputs](../data/benchmark_v24.json) from local revision `d289284db7c50239246fe4a8967168bc9745d92b`. A SHA-256 check disables this comparison if the [benchmark input](../data/california_wildfire_benchmarks.json) changes.
- Each `benchmarks` row includes weather provenance, timing evidence, raw and alternative acreages, and eligible prior-year estimates with bounds. Refreshing source data can change the scores in this document.
