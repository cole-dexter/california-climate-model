# Weather behind the wildfire benchmarks

The offline archive links each fire to its own station reports. For six fires it also contains the weather predicted by a single operational NOAA HRRR run available before the recorded incident start. These experiments change the weather input. Dry days, fuel, terrain and acreage targets remain assumptions from the benchmark set. Even the HRRR subset is a retrospective experiment. It does not establish real-time prediction skill.

| Input | Fires | Hours | Interpretation |
|---|---:|---:|---|
| Station, documented start | 11 | 174 | Weather observed around and after the recorded start |
| Station, date only | 19 | 432 | Weather in a local calendar window with uncertain growth timing |
| HRRR, documented start | 6 | 108 | Forecasts covering the same hours as a subset of the station cases |

The two controls have no corresponding incidents. They are excluded from both archives. Compare predictions only on common cases and matching valid times. Station results may use observed weather that was unknowable at ignition. Forecast availability covers meteorology only. Benchmark-specific assumptions can still reflect later knowledge.

## Clock and provenance

Each JSON file in [data/historical_weather](../data/historical_weather/) stores a case ID, metadata with source URLs, and hourly values. The instrument time is retained separately from the nominal weather hour. Elapsed-hour matching uses UTC. Returned valid times use America/Los_Angeles with explicit offsets.

* A documented start comes from CAL FIRE's **Date Started** field, which can differ from actual ignition. Five start dates agree with [the timing audit](../data/benchmark_timing.csv). Six additional agency records cover Camp, Woolsey, Thomas, Valley, Glass and McKinney. Their pages and local times are listed in [the builder](../scripts/archive_weather.py). The incident page supplies timing only and does not certify the benchmark's acreage or growth interval.
* For a date-only record, the reference window is centered on local noon for the benchmark duration. `start_time` identifies the **window boundary**. Ignition time is unknown. This includes Line and Bridge, whose agency start dates precede the benchmark dates. The `timing` field and `reason` explain these cases. They are excluded from the forecast comparison.
* The first sample is the first full clock hour **after** the boundary. A 10:30 Pacific start uses 11:00, 12:00 and so on. This leaves a fractional-hour offset. Temperature, humidity and wind are hourly samples. Precipitation is the preceding hour's accumulation, with the station reset minute specific to its report.

## Station observations

The [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/request/download.phtml) provides [public-domain data](https://mesonet.agron.iastate.edu/disclaimer.php) from the California ASOS/AWOS network, including routine METARs. The builder checks up to 12 nearest stations operating on the date within 80 km. It favors stations within 1,000 m of the benchmark elevation, then ranks by horizontal distance. One station must cover every hour. Within ±20 minutes, the closest complete routine report wins. A single missing wind report can use the same station's [NCEI minute archive](https://mesonet.agron.iastate.edu/request/asos/1min.phtml) at the nominal hour. This occurred at STS for Glass and SIY for McKinney. The relevant rows and additional URLs are flagged.

The included stations lie 10.42–60.91 km from the fire coordinates. **Fourteen** are more than 30 km away and **eleven** differ by more than 500 m in elevation. Metadata flags these cases, variable wind direction, trace rain and maintenance indicators. These are regional proxies. In particular, Mammoth Airport and the Creek Fire are on different sides of the Sierra. Offshore gusts and canyon winds can diverge sharply from airport measurements. No lapse-rate or wind correction is applied. Local RAWS or colocated station checks should precede regional calibration.

Air temperature is converted from °F to °C, relative humidity remains percent, sustained wind converts from knots by multiplying by 1,852/3,600 and precipitation converts from inches to millimeters by multiplying by 25.4. Trace precipitation is stored as zero with a flag. Where METAR explicitly reports variable winds or calm and omits direction, zero is a schema placeholder. The area calculation uses speed. Those rows should be excluded from direction scoring. Pressure, cloud, visibility and UV have no matched measurement in these extracts. Their schema defaults are 1,013.25 hPa, 0%, 18 km and 0 respectively. UV drying is therefore disabled in the station and HRRR comparisons.

## Forecast cutoff

The builder uses [NOAA HRRR](https://registry.opendata.aws/noaa-hrrr-pds/) full forecast cycles for documented starts from 2021 onward, after the transition to HRRRv4. The most recent 00, 06, 12 or 18 UTC cycle at least three hours before the recorded start is eligible. For **every** required forecast lead it checks the upstream GRIB2 object's `Last-Modified` header against that start. The metadata preserves each value in `published`. The latest value is `issue_time`, a conservative availability proxy for the complete window. `cycle_time` is the model initialization time. Neither value proves that a particular user received a forecast. The reader rejects missing, late or inconsistent release evidence.

| Fire | Cycle UTC | Complete by UTC | Recorded start UTC |
|---|---|---|---|
| McKinney | 2022-07-29 18:00 | 19:27:59 | 21:16 |
| Corral | 2024-06-01 18:00 | 19:13:12 | 21:39 |
| Park | 2024-07-24 18:00 | 19:27:21 | 21:52 |
| Airport | 2024-09-09 12:00 | 13:33:06 | 20:21 |
| Palisades | 2025-01-07 12:00 | 13:14:29 | 18:30 |
| Eaton | 2025-01-07 18:00 | 19:16:37 | 02:18 on January 8 |

The [University of Utah HRRR-Zarr archive](https://mesowest.utah.edu/html/hrrr/zarr_documentation/html/zarr_variables.html) provides compact extracts of these operational forecasts. Utah may re-encode older tiles, so the cutoff uses the original NOAA files. The script reads the nearest 3 km Lambert conformal grid cell and matches each variable's own UTC time axis. It converts 2 m TMP from kelvin, reads 2 m RH and hourly surface APCP, and rotates 10 m UGRD/VGRD from grid axes into meteorological direction from true north. The archive contains forecast cycles exclusively. No analysis fields, observed weather updates or later runs enter these six forecast sequences.

## Run and refresh

The application reads the bundled JSON offline. Call `benchmark_weather(case, "observed")` or `benchmark_weather(case, "forecast")` for a pair of weather rows and metadata. An unverified or incomplete series returns an empty list and an explicit reason. A separate synthetic profile can still serve as a comparator.

From the repository root, the following commands run the offline checks and optionally rebuild the extracts. Only the forecast builder requires Numcodecs. The source archives can change, so review diffs before adopting refreshed benchmark inputs.

```sh
python -m pytest -q tests/test_historical_weather.py
python scripts/archive_weather.py observed
python -m pip install numcodecs
python scripts/archive_weather.py forecast
```
