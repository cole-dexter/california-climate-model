# Historical checks of six weather thresholds

`GET /api/v1/validation/hazards` compares the Observatory's weather indicators on **archived operational NOAA HRRR forecasts** with the same indicators computed from independent airport reports. The forecast archive comes directly from historical HRRR runs, independently of the live Open-Meteo feed. The study cannot measure past performance of the app, its synthetic scenarios or its live provider. No analysis, reanalysis, fire reconstruction or replacement profile enters the forecast column.

## Study design

The archive covers 11 selected forecast cycles in 2022–2025, plus a second cycle **exactly seven days after each one**, regardless of the weather. All windows use the same station list and lead range. The sample includes September 2022 and July 2024 heat, atmospheric rivers, Tropical Storm Hilary, winter precipitation and January 2025 Santa Ana winds. The later dates supply additional chances for false alarms and correct negatives. Some later dates also had severe weather.

Dates were selected retrospectively. The initial panel of 14 stations and 18 cycles yielded only six station-hours of precipitation at or above 12.7 mm. We retained it and added six coastal stations and two additional storms with their corresponding later dates to study rare precipitation. The expansion stopped when NOAA file metadata for March 17, 2023 was unavailable. The March 10 and 17 pair was excluded together. Thresholds stayed fixed. This design overrepresents hazardous weather and does not estimate statewide event frequency. Forecast cycles can cover the same episode, and nearby locations, consecutive hours and overlapping three-hour sums are correlated. A single storm can contribute many paired station-hours.

## What counts as a forecast

1. The cycle is the HRRR initialization time in UTC. Use forecast hours 5–24 inclusive. For every lead, check the archived [NOAA HRRR surface file](https://registry.opendata.aws/noaa-hrrr-pds/) S3 Last-Modified time against a fixed cutoff three hours after initialization. Reject a file timestamp before initialization or after cutoff. Forecast valid times are therefore **2–21 hours beyond the cutoff**. This evidence dates the upstream files. It cannot establish when a particular user received a product.
2. Read the [University of Utah HRRR-Zarr](https://mesowest.utah.edu/html/hrrr/) derived forecast arrays with the `_fcst.zarr` suffix. Match each variable's embedded UTC time coordinate to its forecast valid hour. The derivative store may have been built later or use reduced precision. Use the nearest 3 km grid center under the HRRR Lambert conformal projection, within 2.15 km of each station. Use 2 m temperature and relative humidity, 10 m wind magnitude from both horizontal components and one-hour accumulated water equivalent.
3. Request [Iowa Environmental Mesonet routine ASOS reports](https://mesonet.agron.iastate.edu/request/download.phtml) at 20 California airports. Match the closest complete report within 15 minutes of each valid hour, choosing the earlier report on a tie. Convert °F to °C, knots to m/s and inches to millimetres. A trace is below the gauge reporting threshold and is counted as zero. Missing measurements remain excluded. The combined panel requires temperature, humidity, sustained wind and precipitation for the forecast, station observation and persistence comparison.
4. Persistence uses a separate station report matched to the same nominal UTC hour one day earlier. Require its observation time to precede the cutoff, and the cutoff to precede even the beginning of the verification report's trailing precipitation hour. Actual station dissemination latency is unknown. The baseline never uses an observation from inside the forecast window.

All times in the evidence files include UTC offsets. Overnight windows follow Pacific local time. Airport gauges typically end a few minutes before the clock hour, which can shift a rain burst into an adjacent bin. Airport exposures, model terrain and mountain snow-gauge losses can also differ. IEM flags a possible maintenance issue in some METARs with a dollar sign. A sensitivity table, `without_maintenance_flags`, repeats all calculations with pairs flagged in either the verification or persistence report removed. This screening cannot guarantee sensor quality.

## Indicators and counts

The heat and Fosberg checks use the shared [statewide calculations](statewide.md). Overnight minimum uses the [hourly outlook](hazards.md) rule. A positive requires meeting or exceeding the following cutoffs on the forecast and independently on the observed inputs.

| Indicator | Threshold and sample |
|---|---|
| Heat exposure | 38 °C. Higher of dry-bulb temperature and shade heat index, with the existing dry-bulb fallback. |
| Hourly precipitation | 12.7 mm of water equivalent in the hour ending at the sample. |
| Three-hour precipitation | 25.4 mm in three consecutive matched hours. Windows never bridge a gap or forecast cycle. |
| Sustained wind | 9 m/s, the wind component of the compound screen. Gusts are excluded. |
| Fosberg FFWI | 40 on the dashboard's 0–100 scale, based on temperature, wind and relative humidity. |
| Overnight minimum | 24 °C minimum across a complete 22:00–06:00 Pacific night, counted once at 06:00. |

There are no direct flood, debris flow, smoke attribution, lightning strike, illness or ignition labels in these station reports. The precipitation measures test the rain thresholds alone. They do not verify stream response, the presence of atmospheric rivers or on-the-ground damage. Heat and fire-weather outcomes are derived from observed weather, with the same formula applied to both sides. Formula bias itself cannot be assessed this way.

A hit requires forecast and observation positives. A miss is observed only. A false alarm is forecast only. A correct negative is neither. Precision divides hits by forecast positives. Recall divides hits by observed positives. The critical success index divides hits by hits plus misses plus false alarms. Undefined percentages are null. Mean absolute error and signed bias use the indicator's own unit over all eligible samples. Positive bias means the forecast was higher than observed. Each persistence comparison uses exactly the same observations.

## Bundled results

There are **8,686 matched station-hours out of 8,800 possible**, with 403 trace observations and 2,949 pairs carrying a maintenance flag in at least one report. The high flag count makes the sensitivity check particularly important. HRRR had lower mean absolute error than previous-day persistence for five of the six indicators. At the hourly precipitation threshold it still missed 14 of the 16 observations exceeding or meeting the threshold. Overall error in a dry-dominated sample can hide poor performance on extreme rainfall.

After excluding flagged pairs, 5,737 station-hours remain. Heat recall changes from 85.34% to 85.03%, hourly precipitation from 12.50% to 20.00% (two hits among ten observed positives), and sustained wind from 29.88% to 28.57%. The MAE ranking against persistence stays the same for all six indicators.

| Indicator | Hits | Misses | False alarms | Correct negatives | HRRR MAE | Persistence MAE |
|---|---:|---:|---:|---:|---:|---:|
| Heat exposure (°C) | 227 | 39 | 39 | 8,381 | 1.64 | 1.88 |
| Hourly precipitation (mm/h) | 2 | 14 | 12 | 8,658 | 0.34 | 0.44 |
| Three-hour precipitation (mm) | 9 | 30 | 27 | 7,647 | 0.86 | 1.31 |
| Sustained wind (m/s) | 101 | 237 | 116 | 8,232 | 1.45 | 2.07 |
| Fosberg FFWI | 69 | 103 | 55 | 8,459 | 4.84 | 6.51 |
| Overnight minimum (°C) | 9 | 7 | 0 | 102 | 1.67 | 1.27 |

## Reproduction

The runtime reads `data/hazards/forecast_events.json` and `data/hazards/forecast_pairs.csv.gz` offline. The manifest records the exact observation requests, forecast Zarr roots, per-lead NOAA GRIB file URL pattern and publication times, station coordinates and elevations, grid indices and distances, and an uncompressed CSV checksum. The CSV records UTC cycles, valid times, observation and prior-day timestamps, maintenance and trace flags, and all three sets of inputs. Temperatures are °C, humidity is percent, wind is m/s and precipitation is mm. The reader checks the digest, station and grid matches, publication cutoff, UTC times, expected lead hours and unique station-hour keys. Missing or invalid evidence yields an unavailable study.

Run `python -m pytest tests/test_hazard_validation.py` from the checkout for offline tests. Refreshing requires the project's Python dependencies, `numcodecs`, network access and space for several hundred MB of compressed weather tiles. A refresh stops on unavailable source records. To rebuild with a reusable download cache, run the following in the repository environment.

```sh
python scripts/archive_hazard_validation.py --cache /tmp/california-hazard-archive
python -m pytest tests/test_hazard_validation.py
```

Omit the cache argument for a new source retrieval. Public archives can revise historical data. Recheck the counts and error metrics after any refresh.
