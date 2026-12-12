# Weather evidence and forecast correction

Open **Evidence → Weather**. The correction trial reads a bundled archive offline. Choose **Load site data** to query public products for the active map point. Some providers receive the selected location. Site data and trial results leave the operational hazard, spread and alert defaults unchanged.

## Forecast experiment

`GET /api/v1/hazard-evidence/forecast-skill` returns pooled scores, per-cycle scores, training counts and the last eligible training cycle. The dashboard lets you inspect any test cycle and download the report. Reproduce the full comparison locally with

```sh
python -c 'import json; from src.climate.hazard_skill import forecast_skill; print(json.dumps(forecast_skill(), indent=2))'
```

The [verification archive](hazard-validation.md) pairs issued NOAA HRRR forecasts at leads 5–24 h with California airport observations from the Iowa Environmental Mesonet. The integrity checks cover the archive checksum, provider URL, publication before the cycle +3 h cutoff, grid separation, observation times and duplicate pairs. The persistence baseline uses the previous day's observation at the same site and nominal UTC hour. Every method scores exactly the same pairs. This experiment retains maintenance-flagged reports to match the archive's primary analysis.

For each test cycle, refit from earlier cycles initialized at least 49 hours before it. The last training target occurs at lead 24 h. The remaining 25 hours allow for a reporting offset up to 15 minutes and a day of reporting delay. Airport archives can contain later corrections. At least six eligible cycles are required. The first eligible test has seven earlier cycles because of the spacing of the storms. Later tests may use previous test cycles after the gap.

- Wind correction uses the median of observed minus forecast sustained speed by airport.
- Rain correction uses the median of observed minus forecast depth among airports with similar forecast hourly depth. The lower edges of the bins are 0, 0.25, 1, 3, 6 and 12.7 mm.
- Multiply each median by `n / (n + 40)` for the group's prior sample count, add it to the raw forecast and floor the result at zero. An unseen group leaves HRRR unchanged. The shrinkage and bins are experimental choices.

### Bundled results

There are 5,914 paired station-hours per method in 15 test cycles from January 2023 through January 2025. Mean absolute error (MAE) and signed bias (forecast minus observation) use the units in the first column. Thresholds are inclusive.

| Indicator | Method | MAE | Bias | Hits | Misses | False alarms | Recall |
|---|---|---:|---:|---:|---:|---:|---:|
| Wind ≥9 m/s | Prior day | 2.1729 | −0.3790 | 14 | 240 | 147 | 5.51% |
| Wind ≥9 m/s | HRRR | 1.4532 | −0.2826 | 74 | 180 | 84 | 29.13% |
| Wind ≥9 m/s | Adjusted | 1.4128 | −0.0515 | 87 | 167 | 89 | 34.25% |
| Rain ≥12.7 mm/h | Prior day | 0.4343 | −0.2171 | 0 | 8 | 1 | 0% |
| Rain ≥12.7 mm/h | HRRR | 0.2958 | −0.0356 | 1 | 7 | 8 | 12.50% |
| Rain ≥12.7 mm/h | Adjusted | 0.2844 | −0.1133 | 0 | 8 | 6 | 0% |

**Keep both corrections experimental.** Wind picked up 15 hours HRRR missed and lost two HRRR hits. That gave 13 more high-wind detections and five additional false alarms. The retrospective test compares total misses, mean absolute error and critical success index against each reference. The API also reports gained and lost detections separately against each reference. Rain reduced mean error but missed all eight heavy hours. The panel contains selected storm, heat and control windows. Spatial and temporal correlation reduce the effective sample size. A prospective evaluation across more seasons, terrain and storm intensities would be needed before changing operational forecasts. These scores say nothing directly about damage, flood incidence, fire occurrence or smoke exposure.

## Site evidence

`GET /api/v1/hazard-evidence/sources?latitude=34.075&longitude=-118.536` accepts coordinates in the California bounding region. Requests use fixed provider hosts, point geometry and product names. The API accepts no credentials, files, remote URLs or filesystem paths. Responses include `checked_at`, an available product count and a `sources` array. Each entry has a provider URL, type, availability, timestamp where appropriate, explanatory detail and readings with explicit units. UTC timestamps refer to different periods across products. Missing or invalid readings stay unavailable. A zero is a valid measurement.

The server caches point reports for five-minute buckets, regional MRMS bytes for ten-minute buckets, and hour-specific smoke and AirNow files by product hour. A bounded worker pool gives the group eight seconds per query. More than two simultaneous site checks per process can return HTTP 503 with a retry interval. Providers can impose additional limits. Web requests do not update the offline archive.

| Product | Reading and scope |
|---|---|
| [NOAA MRMS](https://www.nssl.noaa.gov/projects/mrms/) | Latest MultiSensor_QPE_01H_Pass2 GRIB2 grid cell. Millimeters accumulated during the hour ending at the product time. Roughly 1 km grid, delayed publication, maximum age six hours. Screened against 12.7 mm in one hour. |
| [USGS watershed](https://hydro.nationalmap.gov/arcgis/rest/services/wbd/MapServer/6) | Unique intersecting HUC12 subwatershed name, code and mapped area in km². |
| [USGS discharge](https://api.waterdata.usgs.gov/ogcapi/v0/collections/latest-continuous) | Closest eligible gauge within 50 km and six hours. Parameter 00060 in ft³/s multiplied by 0.028316846592 gives m³/s. The gauge can drain a different basin. Local flood stage requires additional information. |
| [NOAA GEFS via Open-Meteo](https://open-meteo.com/en/docs/ensemble-api) | GFS seamless ensemble. Next 24 hourly endpoints from the current UTC hour. Compute the median and 10th–90th percentiles of member precipitation totals. Separately count members with any hour ≥12.7 mm or wind ≥9 m/s. Use only members with both 24-hour series complete, at least 16 of 31. Shares are uncalibrated and the service does not supply cycle provenance in this response. |
| [EPA AirNow](https://files.airnowtech.org/airnow/docs/HourlyAQObsFactSheet.pdf) | HourlyAQObs file two whole UTC hours back. Nearest active PM₂.₅ monitor within 50 km. Preliminary measured concentration in µg/m³ for the hour beginning at the timestamp. Includes all sources. |
| [NOAA HRRR-Smoke](https://registry.opendata.aws/noaa-hrrr-pds/) | Cycle three UTC hours back, forecast lead four hours. Fetch only the indexed 8 m MASSDEN field using a bounded byte range. Multiply kg/m³ by 10⁹ for µg/m³. The forecast represents smoke only and cannot be directly compared with earlier all-source AirNow PM₂.₅ as a verification pair. |
| [USGS postfire debris flows](https://www.usgs.gov/programs/landslide-hazards/science/postfire-debris-flow-hazards) | Most recent intersecting mapped basin assessment. The combined hazard class belongs to the published historical storm scenario. Coverage is selective and the class can age as vegetation recovers. |

### Operator-installed files

For either optional layer, set `CA_HAZARD_DATA_DIR` to a trusted, read-only directory visible to the API process. The dashboard labels both as local files and reports missing coverage explicitly. Do not put Earthdata credentials in the directory.

- **[NASA SMAP L4 SPL4SMGP](https://nsidc.org/data/spl4smgp/versions/8)**. Acquire an original global geophysical HDF5 granule using Earthdata access. Keep the original `SMAP_L4_SM_gph_YYYYMMDDThhmmss_…_001.h5` filename. Select the latest completed three-hour interval by the filename's UTC midpoint. Sample the nearest 9 km EASE-Grid cell within 10 km using `cell_lat` and `cell_lon`. Surface (0–5 cm) and root-zone (0–100 cm) water content use `Geophysical_Data/sm_surface` and `sm_rootzone` in m³/m³. Values outside 0–0.9 and fill values are rejected. The estimate assimilates satellite observations into a land model. Check the date before interpreting it as antecedent moisture.
- **[USGS / USFS Monitoring Trends in Burn Severity](https://burnseverity.cr.usgs.gov/direct-download)**. Obtain an individual fire's classified 30 m dNBR6 GeoTIFF. Install it as `mtbs_dnbr6.tif` with `mtbs.json` containing `product` equal to `MTBS_dNBR6`, `event` equal to the fire name or ID, and `postfire_date` equal to the actual postfire image date in YYYY-MM-DD format. Use the original projected meter grid. The point class is the containing pixel. The neighborhood fraction counts moderate and high pixels (3 and 4) among classes 1–4 in the surrounding 33 × 33 pixels. No-data, increased greenness and special classes are excluded. The dashboard shows the resulting denominator. This square is independent of basin boundaries. Vegetation burn severity cannot directly establish soil burn severity or debris-flow probability.

Run the offline checks with `python -m pytest tests/test_hazard_evidence.py tests/test_hazard_validation.py`.
