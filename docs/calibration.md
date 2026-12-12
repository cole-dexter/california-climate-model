# Discovery calibration

**The experimental adjustment stays on hold.** Across 4,109 California station-days in January–November 2026, it lowered mean squared probability error by 6.5% relative to the original model. However, its average prediction was still 3.79 percentage points too high. The research limit is three points. The original [discovery forecast](occurrence.md) remains the default.

## Reading the replay

Open **Evidence → Discovery** or request `GET /api/v1/validation/calibration`. All three forecasts target a day with at least one reported WFIGS wildfire discovery assigned to the nearest station within 40 km. Each row uses the same eligible days. Of 4,676 possible station-days across 14 stations, 4,109 qualified for scoring and 1,109 had a report (26.99%). A station missing weather contributes no score.

| Forecast | Mean prediction | Brier score | Expected calibration error |
|---|---:|---:|---:|
| Experimental correction | 30.78% | 0.15292 | 5.63 pp |
| Original weather model | 32.59% | 0.16362 | 6.92 pp |
| Station × month baseline | 32.10% | 0.16709 | 7.61 pp |

The Brier score averages squared differences between each probability and the observed 0 or 1. Expected calibration error (ECE) averages absolute predicted-versus-observed gaps across ten equal-width probability bins, weighted by the number of forecasts per bin. ECE can hide errors within a bin. The API includes predicted and observed rates for each occupied bin under `metrics.*.reliability`.

The experimental Brier score minus original was **−0.01070** (95% interval −0.01463 to −0.00730). Versus the seasonal baseline it was **−0.01417** (−0.01772 to −0.01087). These paired intervals resample 48 nonempty seven-day blocks 2,000 times, keeping all stations together within a block. They describe uncertainty conditional on the recorded predictions. The adjustment is held fixed during resampling. Serial dependence beyond a week, reporting changes and inspection of this archive during development limit interpretation.

Nine of 13 scored stations improved. At Palm Springs the Brier score fell by 0.0773. At Blue Canyon it rose by 0.0085. Eureka had no eligible days. Select any station-month in the grid to inspect local results and the full-period comparison.

## What each forecast can use

The [correction](../src/fire_risk/calibration.py) keeps the original coefficients, D−2 weather cutoff and station-by-month reference fixed. For a target Pacific day D, issuance happens on D−1. Verification for day T first becomes eligible on T+8, after seven full intervening days. The latest usable day is therefore **D−9**. For example, a July 15 target issued July 14 can use outcomes through July 6. The trailing window spans at most 90 calendar days and restarts January 1. Dates with missing scores stay missing.

The historical replay uses a frozen archive with that delay. WFIGS records may have been entered late or revised. The archive cannot establish exactly which outcomes were available on each issue date. These results are retrospective. A forecast sees neither its own outcome nor outcomes from other stations on the same date.

The method `station-region-v1` updates only the log odds. Latitude bands define peers in the south (below 35° N), central band (35° to below 38°) and north (38° and above). These broad bands are a modeling assumption. For original probability p and binary report outcome y, let R be the sum of y − p and I the sum of p(1 − p) over the available window.

1. For other stations in the band, compute the regional adjustment R / (12 + I).
2. For the target station, compute (R + 8 × regional adjustment) / (8 + I).
3. Limit each adjustment to ±log(2). Add the station adjustment to the original log odds.

The two fixed penalties shrink noisy estimates toward the original model and the regional pattern, respectively. The odds can at most double or halve. With no eligible history anywhere in the band, the prediction is unchanged.

## Data checks and decision rule

The station grid checks observed event frequency against the seasonal forecast on the same days. A station-month needs at least 20 scored days for a rate flag. The absolute residual count must reach both 10% of scored days and twice the square root of summed seasonal p(1 − p). A coverage flag marks fewer than 80% eligible days or a decline of at least 15 percentage points from the previous month. Multiple flags can occur together. The archive has 62 flagged station-months, including 24 low-rate, 13 high-rate, 26 low-coverage and nine coverage-drop flags. The plus and minus signs take precedence in the grid. Select the cell for all flags.

These are screening thresholds. Correlated fires, weather, station outages, changing report practices and chance can all create flags. A flag does not identify the cause. Flags never change the predictions or remove scores.

All six checks must pass for review.

- At least 90 distinct scored dates and ten stations with at least 30 scores each.
- At least 80% of possible station-days scored.
- Lower Brier score than the original at more than half the stations with 30 or more scores.
- Absolute mean bias within three percentage points and no greater than the original absolute bias.
- Upper paired 95% Brier difference bound below zero against the original.
- Upper paired 95% Brier difference bound below zero against the seasonal baseline.

A historical pass is labeled `replay_pass`. A separate prospective pass is labeled `review`. Neither switches the default automatically.

## Independent local records

Use the [prospective setup](prospective.md) with the dashboard database. Each Pacific day, verify older forecasts first and then issue tomorrow's estimates.

```sh
california-climate prospective verify
california-climate prospective issue
california-climate prospective summary
```

Issuance stores the experimental probability, method, historical cutoff and sample counts alongside the original forecast. Only records with matching model and network hashes, a timely issuance and a completed verification by the beginning of the new issue run can inform the correction. The first forecasts have little or no history. The same rules apply after each annual reset.

The read-only `GET /api/v1/validation/prospective` response includes `experimental_calibration`. It compares stored estimates with the original and seasonal probabilities on the same verified cases. It never adds a missing estimate to an earlier record. Groups are separated by model and network hashes. Scores require the current network digest. Coverage counts all January–November station-days between the first and last scored dates in each group. Missing or delayed verification can also lower local coverage. Individual station records stay local. The archive export never pulls in this database.

Run `python -m pytest -q tests/test_calibration.py tests/test_prospective.py` to reproduce the offline checks.
