# Wildfire discovery probabilities

The v2.5 experimental model estimates the chance of at least one recorded wildfire discovery in a station's catchment on a Pacific calendar date. Each report belongs to the nearest of 14 California stations if it lies within 40 km. The catchment can therefore cover less than the full circle. The estimate describes an area, across fires of all sizes and causes. It cannot establish ignition time, risk to a property, spread, final acreage or evacuation needs.

**Use this model for retrospective research.** During January–November 2026, predictions averaged 32.6% against a 27.0% observed frequency. Of the 511 predictions between 70% and 90%, only 38.4% had a discovery. Fresno and Palm Springs account for 356 of those predictions. Follow official warnings for safety decisions.

## Run an archived case

With the API running, request the list of stations and available dates, then replay one of them.

```sh
curl 'http://localhost:8000/api/v1/occurrence/summary'
curl 'http://localhost:8000/api/v1/occurrence/outlook?station_id=KRDD&date=2026-07-15'
```

Redding on July 15 used July 13 weather. The model estimated 76.4% with a 70.9–81.1% interval for the fitted probability. The archive had zero qualifying reports. The response labels the case `historical` and returns the outcome separately. With no arguments, the endpoint uses the latest eligible Redding date in this snapshot.

## Predict with supplied weather

Use complete daily observations through **D−2**, where D is the target date. The intervening day allows time to obtain the daily summary. This example uses illustrative values. No live observations are fetched or stored.

```sh
curl -X POST 'http://localhost:8000/api/v1/occurrence/predict' \
  -H 'Content-Type: application/json' \
  -d '{"station_id":"KRDD","target_date":"2027-07-01","weather_date":"2027-06-29","risk_score":0.6,"vpd_kpa":2.5,"wind_ms":8.0,"rain_7d_mm":1.2}'
```

The equivalent pure function only needs the [JSON model](../data/occurrence/model.json) and supplied inputs.

```python
from datetime import date
from src.fire_risk.occurrence import load_model, predict_occurrence

result = predict_occurrence(
    "KRDD", date(2027, 7, 1), date(2027, 6, 29),
    risk_score=0.6, vpd_kpa=2.5, wind_ms=8.0, rain_7d_mm=1.2,
    model=load_model(),
)
print(result["probability"], result["lower"], result["upper"])
```

All probabilities use 0–1. The example yields approximately 0.657 with bounds 0.578–0.729. The baseline probability uses only station and target month. The forecast response excludes observed outcomes.

| Field | Definition |
|---|---|
| `risk_score` | Daily v2.4 weather and terrain index, 0–1. Use the same daily aggregation, moisture initialization and inputs as `generate_scores` in the training script. |
| `vpd_kpa` | Proxy in kPa given by `0.6108 × exp(17.27 T / (T + 237.3)) × (1 − RH/100)`, using the daily high T in °C and minimum RH in percent. The extremes can occur hours apart. |
| `wind_ms` | Daily maximum non-gust wind in m/s. |
| `rain_7d_mm` | Total precipitation in mm for D−8 through D−2 inclusive. |

The forecast accepts trained station-month combinations after the training period, January through November. The API rejects unsupported dates, wrong lags and measurements outside the training ranges with HTTP 422. The summary lists exact limits. A missing eligible archived day produces HTTP 404. Missing or inconsistent model files produce HTTP 503. The caller must verify observation completeness, station identity and units. Passing these checks cannot guarantee that future weather or reporting practices resemble the training sample.

## Evidence

The same 4,109 eligible station-days include 1,109 positive days and 3,000 days with no matching report. The holdout covers 13 stations. Eureka lacked complete humidity observations. Its geographically assigned incidents stay with Eureka even when weather is missing.

| January–November 2026 | Station × month | With lagged risk and weather |
|---|---:|---:|
| ROC AUC | 0.7898 | 0.8038 |
| Within-station, within-month AUC | 0.5000 | 0.5602 |
| Average precision | 0.6251 | 0.6462 |
| Brier score | 0.1671 | 0.1636 |
| Mean forecast | 32.10% | 32.59% |
| Expected calibration error | 7.61 points | 6.92 points |
| Hits among two daily selections | 429 of 668 | 428 of 668 |

The AUC gain was 0.0141 with an approximate paired 95% interval of 0.0055 to 0.0227. Most discrimination comes from geography and season. The within-group comparison weights event and non-event pairs equally and awards half credit for ties. The daily selection exercise picks the highest probabilities, breaking ties by ascending station code. The modest ranking gain did not improve this capacity-limited result.

Expected calibration error is the count-weighted absolute gap between mean forecast and observed frequency in ten equal-width bins. Lower Brier scores and smaller calibration errors are better. See the [reliability bins and paired comparisons](../data/occurrence/evaluation.json). The 2026 outcomes were held outside all fitting and scaling, but the prior v2.4 review explored this same sample. An independent prospective year and new locations are still needed.

## Sources and method

1. The [NIFC WFIGS incident archive](https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0) supplied 76,581 distinct valid, non-quarantined `WF` reports for California from January 2021 through November 2026. Use initial coordinates, falling back to point geometry, and convert discovery time to America/Los_Angeles. Of 76,564 reports with usable coordinates, 23,580 lay within the catchments. Collapse reports by station and date. An absent report in the complete query counts as a negative day. Reporting delays, population, agency coverage, revisions and duplicate dispatches can affect the outcome.
2. [Iowa Environmental Mesonet CA_ASOS](https://mesonet.agron.iastate.edu/cgi-bin/request/daily.py) supplied daily summaries from July 2020. Initialize the moisture codes in chronological order, reset state on missing or invalid observations and require 11 consecutive complete dates. Reset the dry spell at 0.5 mm rain. Use the daily high, minimum RH, maximum non-gust wind and daily rain divided by 24 in the risk engine with actual 24-hour precipitation for the moisture codes. The v2.4 risk index contains a synthetic ensemble. The occurrence fit uses observed report outcomes. Airport readings can differ from nearby terrain.
3. Fit L2 logistic regression on the 22,660 eligible January–November station-days of 2021–25, with 7,015 positives. Use one categorical effect per station × target month plus four continuous features standardized on training rows. This calibrates the index against historical reports while accounting for local seasonality. The baseline uses the same fit without weather predictors.
4. Test an additional sigmoid calibration on predictions for 2023–25 generated from strictly earlier years. In 2024 and 2025, fit the sigmoid on earlier out-of-year predictions and compare pooled forward Brier loss. The direct fit scored 0.12509 versus 0.12542 with the extra sigmoid, so the released model keeps direct probabilities. The separate sigmoid also worsened 2026 Brier loss to 0.16747. The script records both results.
5. Estimate coefficient covariance with 300 training bootstrap replicates. Resample consecutive 14-day blocks within each year with all stations together, retaining the shorter final block. Hold feature scaling and the calibration choice fixed. Transform the fitted logit plus or minus 1.96 bootstrap standard errors back to probabilities. These approximate bounds cover sampling uncertainty in fitted coefficients. Reporting shifts, measurement errors and the binary outcome itself are outside their scope. For AUC, use 2,000 separate paired block draws over 2026 with the fits fixed.

## Regenerate

The [snapshot manifest](../data/occurrence/source_snapshot.json) records the source query, retrieval time and checksums. The [training script](../scripts/train_occurrence.py) requires the repository's Python dependencies. Run from the checkout root. The first command rebuilds coefficients and evaluation from local checked inputs. The second also recalculates the frozen daily scores with the checkout's current risk engine. Both rewrite generated files in the chosen directory.

```sh
python scripts/train_occurrence.py
python scripts/train_occurrence.py --rescore
python -m pytest -q tests/test_occurrence.py
```

Use an empty destination to retrieve updated public archives. For a subsequent year, set `--holdout-year` after November is complete and allow time for delayed records. Source revisions can affect both positives and negatives.

```sh
python scripts/train_occurrence.py --refresh --holdout-year 2026 --directory /tmp/occurrence-refresh
```

Review the regenerated evaluation and coverage before deploying the files together. Restart the API after changing the snapshot. The deployed scorer reads plain JSON coefficients and covariance terms without loading a pickled estimator.
