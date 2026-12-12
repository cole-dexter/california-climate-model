# Reaching 100 acres after wildfire discovery

By default, for a California wildfire reported at **more than zero and less than 100 acres**, the model estimates the probability that its recorded final size reaches **at least 100 acres**. It describes fires with both sizes on file. Only 21 fires reached the threshold in the 2026 test sample, and the model underestimated their frequency. Use it as a research baseline. It cannot establish whether a fire will start, how quickly it will spread or when to evacuate.

Supplying discovery acreage selects a [separate fire-out experiment](#optional-discovery-acreage-experiment) with a different outcome.

## Query the final-size model

With the API running, request the backtest summary or supply the coordinates, calendar month and Pacific local hour of discovery.

```sh
curl 'http://localhost:8000/api/v1/severity/summary'
curl 'http://localhost:8000/api/v1/severity/outlook?latitude=40.58&longitude=-122.39&month=7&hour=14'
```

The Redding example represents a July discovery at 2 p.m. It returns a **1.60%** estimate with approximate 95% bounds of **0.72–2.49%**. The API expresses `probability`, `lower` and `upper` on a 0–1 scale. Check the eligibility range before using this model. Its predictors exclude acreage.

The API accepts latitude 32–42.2, longitude −125 to −114, month 1–12 and hour 0–23. It returns HTTP 422 for invalid inputs or fewer than 20 nearby training records. The example has 691. The `sample_within_50km` count uses coordinates rounded to 0.1° and approximate distances across all training months. One statewide model scores every eligible location.

## Backtest

| Discovery period | Eligible fires | Reached 100 acres | Observed rate |
|---|---:|---:|---:|
| Training, January 2022–November 2025 | 15,064 | 104 | 0.69% |
| Test, January–November 2026 | 1,949 | 21 | 1.08% |

The model averaged **0.65%** predicted on the test set. ROC AUC was 0.728 and average precision was 0.044. Its Brier score of 0.01062 barely improved on 0.01067 from assigning every fire the training event rate. Lower Brier scores indicate smaller squared probability errors. The backtest includes all 1,949 test fires, including 11 at locations with too few nearby records for an API estimate.

## Data and uncertainty

The [WFIGS incident query](../data/severity/source.json) returned 17,089 valid, non-quarantined California wildfire reports from January 2021 through November 2026 with positive recorded final acres and discovery acres strictly between 0 and 100. The script deduplicates by IrwinID, falling back to the object ID, and requires initial coordinates within 32–43° N and 126–113° W. This left 17,073 records. The fit excludes the two eligible 2021 reports and reserves December 2025 as a one-month gap before testing, excluding 58 more reports.

The [training script](../scripts/train_severity.py) converts discovery timestamps to Pacific time and rounds coordinates to 0.01°. L2 logistic regression uses scaled latitude and longitude plus sine and cosine terms for discovery month and hour. Discovery acreage determines eligibility. Final acreage supplies the binary outcome. The fit has no weather, fuel, terrain or suppression inputs.

The [scorer](../src/fire_risk/severity.py) estimates bounds from the 2.5th and 97.5th percentiles of 200 refits that resample whole training months together across California. These bounds describe sampling uncertainty in the fitted probability. Missing size records, delayed or revised reporting and changes in fire conditions can introduce additional error. The time split uses discovery dates. The archive does not establish when final sizes became available.

## Optional discovery-acreage experiment

Include `discovery_acres` only when you have a reported starting size strictly between 0 and 100 acres. **This selects a different population and outcome.** On WFIGS records marked out, the model estimates the chance that `IncidentSize` is at least 100 acres. The recorded incident size is a proxy for final size. Of 5,501 eligible records, only 187 also had positive `FinalAcres`. One of those crossed the 100-acre threshold in just one field. The remaining records do not establish proxy accuracy.

```sh
curl 'http://localhost:8000/api/v1/severity/summary?with_size=true'
curl 'http://localhost:8000/api/v1/severity/outlook?latitude=40.58&longitude=-122.39&month=7&hour=14&discovery_acres=1'
```

This one-acre Redding example gives **7.06%** with approximate 95% bounds of **3.54–9.55%**, using 123 nearby training reports. The API checks the same 20-report minimum for each model using its own data. It returns HTTP 422 for invalid acreage or too few nearby records. Omit `discovery_acres` to request the original final-size estimate. Comparing these two estimates would conflate differences in starting size, event definition and sample selection.

### What the additional predictor contributes

In the original final-size training set, 15,060 of 15,064 reports listed 0.01 discovery acres. None of the four other fires reached 100 acres. That sample offers little evidence for a size effect. The [additional WFIGS query](../data/severity/discovery_source.json) requires a fire-out timestamp and positive `IncidentSize`. The new training cohort includes 2,486 starts at 0.1 acres, 839 at 1 acre and 481 at 0.01 acres. Rounded or default values may describe reporting practice. Estimates near the upper end of the range depend on few examples.

The model adds `log10(1 + discovery_acres / 0.1)` to the six location and calendar terms. Regularization and the model specification stay fixed for all four evaluations. References use the same training and test records. The size-only model uses just this transformed acreage, the location and time model uses the six original terms, and the constant reference predicts the training event fraction. Lower Brier scores are better.

| Test Jan–Nov | Training events / fires | Test events / fires | Model mean | Observed | ROC AUC | Brier | Size only | Location and time | Constant |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2023 | 57 / 2,070 | 23 / 720 | 2.57% | 3.19% | 0.575 | 0.030868 | 0.030818 | 0.030984 | 0.030943 |
| 2024 | 83 / 2,748 | 24 / 707 | 2.97% | 3.39% | 0.805 | 0.031555 | 0.031878 | 0.032356 | 0.032808 |
| 2025 | 102 / 3,309 | 21 / 1,081 | 2.76% | 1.94% | 0.606 | 0.018747 | 0.018794 | 0.019197 | 0.019179 |
| 2026 | 127 / 4,248 | 9 / 773 | 2.40% | 1.16% | 0.535 | 0.011264 | 0.011243 | 0.011968 | 0.011841 |

**There is no clear improvement over size alone.** In 2026 the model predicted about twice the observed event rate and ranked events poorly. Average precision was 0.165 versus 0.153 for size alone. Of 409 predictions between 2% and 5%, only one fire reached 100 acres. The model's Brier score minus the size-only score was +0.000021, with a paired 95% interval from −0.000392 to +0.000381. Versus location and time alone, the difference was −0.000704 with bounds of −0.001902 to +0.000088. Both include zero. The intervals use 1,000 paired resamples of whole test months and fixed forecasts. Only nine test events and eleven months limit their precision. The API exposes `calibration`, `baselines`, `brier_difference` and the earlier folds in `prior_years`.

### Timing and limitations

The [training script](../scripts/train_severity_discovery.py) deduplicates and checks coordinates as above, then requires discovery at or before the fire-out time, a modification timestamp at or after closure and creation, and no edits after retrieval. This retains 5,501 of 5,617 reports. Fire-out and modification dates determine training eligibility only. Each fit starts in 2021 and includes only incidents discovered, reported out and last modified by November 30 of the year before testing. For 2026, this withholds 455 earlier discoveries with late outcomes or revisions. The API serves the 2026 test fit. No 2026 observations enter its training or the 200 training-month bootstrap fits.

Evaluation includes all eligible test discoveries in the frozen snapshot, including 24 in 2026 below the local density minimum. Active, unreported and slow-to-close fires can be missing, especially late in the latest year. Revised discovery information may differ from what was available in real time. The archive cannot establish how soon a discovery-size estimate was first posted. Use these results for retrospective research only.

## Reuse or refresh

Run from the repository root with the Python dependencies installed. The offline fit verifies the SHA-256 digest of the [incident snapshot](../data/severity/incidents.csv.gz) and rewrites [model.json](../data/severity/model.json) with coefficients, bootstrap fits, local counts and backtest metrics.

```sh
python -m scripts.train_severity
python -m scripts.train_severity_discovery
python -m pytest -q tests/test_severity.py tests/test_severity_discovery.py
```

The optional model has a separate [snapshot](../data/severity/discovery_incidents.csv.gz) and [artifact](../data/severity/discovery_model.json). To retrieve revised public records for the same fixed dates, append `--refresh` to the relevant training command. This replaces the snapshot and source manifest, then retrains. Review any changes to the release counts and metrics before updating the regression tests. Restart the API to load a new model.
