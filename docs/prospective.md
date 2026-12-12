# Testing discovery forecasts before the outcome

**Backtest → New reports** separates historical station skill from probabilities actually recorded by your installation. Both target at least one WFIGS wildfire discovery assigned to a station on a Pacific calendar date. The station must be the nearest of all 14 in the network and within 40 km. The [model and archives](occurrence.md) describe reporting biases and the historical split.

## Historical station results

The application recomputes the 4,109 eligible station-days from January through November 2026 using frozen coefficients. At each station it compares the weather model with a baseline fitted on station and month using exactly the same outcomes. The Brier score is the mean squared difference between the forecast probability and the binary outcome. Skill is one minus the ratio of model score to baseline score. Zero means equal loss, and negative means worse loss. A zero baseline score leaves skill undefined.

Adding lagged weather reduced the Brier score at 11 of 13 eligible stations. The change ranged from −2.12% at Sacramento to +12.49% at Blue Canyon. Eureka lacked eligible weather. Scores vary with event frequency, available days and station coverage. Nearby observations and consecutive days are correlated. The 2026 evaluation was examined during development.

## Collect independent forecasts

Use a persistent database shared with the dashboard. A local SQLite URL is relative to the process working directory unless absolute. A source checkout can run the following from the same directory as the server. Installed wheels expose `california-climate` in place of `python -m src.cli`.

```sh
python -m src.cli prospective issue
python -m src.cli prospective verify
python -m src.cli prospective summary
```

- Run **issue** once per Pacific day after yesterday's weather is available. It predicts tomorrow using weather through yesterday, a two-day lag from the target. The eligible season is January through November. For example, December 31 can issue January 1. The CLI has no backdating option. Only the first successful issuance per station and date can be stored.
- Run **verify** daily. A target becomes eligible after seven complete intervening Pacific days. For example, observations for July 1 can be paired on July 9. Verification retries pending days, keeping the first complete response for each station and date. A later revision to WFIGS will not change that score.
- **summary** reads the local database. The public `GET /api/v1/validation/prospective` route exposes only counts, date range and aggregate scores grouped by fitted model digest. There is no HTTP operation for writing forecasts or outcomes. The historical export excludes this mutable record.
- Collection is opt-in. No recurring process is installed automatically. An existing scheduler can invoke the two commands daily. Avoid overlapping jobs.

## Data checks

The original and [experimental calibration](calibration.md) scorecards apply the same timing checks to stored records. Issuance must fall on the Pacific date immediately before the target. A recorded outcome requires a verification timestamp at or after local midnight eight dates after the target. For July 15, 2027, the last valid issuance minute is July 15 at 06:59 UTC (July 14 at 23:59 Pacific). Verification opens July 23 at 07:00 UTC.

The top-level `excluded_timing` count in the summary identifies records outside those rules. These rows remain in the local database and do not contribute to either scorecard's issuance count, date range, pending count or scores. A timely forecast awaiting its first complete outcome stays pending.

Issuance requests up to 365 days from [IEM daily summaries](https://mesonet.agron.iastate.edu/cgi-bin/request/daily.py). A missing or invalid day resets dry days and fire weather state. Each eligible station needs 11 consecutive complete days through the cutoff, including the seven-day rain accumulation. The daily index uses high temperature, minimum humidity, maximum non-gust wind and precipitation. An unsupported input range leaves the station unissued. The fixed history length and current risk engine can differ from the original training reconstruction.

Records include issuance time in UTC, station, target date, weather cutoff, inputs, model and baseline probabilities, application version and hashes of the model, station network and observed weather rows. Verification uses [NIFC WFIGS](https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0) with the original wildfire, validity, quarantine and California filters. The query uses Pacific midnight boundaries converted to UTC, including the 23-hour and 25-hour days. Duplicate incident IDs count once. Records without initial coordinates can use the reported geometry.

Truncated, inconsistent or failed responses leave the affected day pending. An unmatched station is negative only after a complete query. Verification records the retrieval time and a digest of the returned features. Publication delays, incomplete reporting and edits can still change the interpretation. Local timestamps depend on the host clock. This database is an operator record and cannot independently certify a prediction's date.

The 2026 archive and the local scorecard are separate. No historical case is copied into the prospective table.
