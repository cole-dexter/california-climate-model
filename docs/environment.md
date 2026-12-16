# Environmental observations

Use **Hazards → Nearby observations** to inspect station readings, satellite detections, fuel samples and mapped history around the selected point. Open a satellite source to see the scan end, cloud posting time and delay. In live mode you can reserve 1, 5 or 15 minutes for processing. The same records are available from the API. The default is a small offline archive.

```sh
curl 'http://localhost:8000/api/v1/environment/nearby?latitude=34.1408&longitude=-118.8062'
curl 'http://localhost:8000/api/v1/environment/nearby?latitude=34.1408&longitude=-118.8062&live=true'
curl 'http://localhost:8000/api/v1/environment/nearby?latitude=34.1408&longitude=-118.8062&as_of=2025-01-07T22:05:00Z'
```

The radius defaults to 50 km and accepts values from 1 to 100 km. Geographic queries stay inside the dashboard’s California bounds. The count in each source describes returned records. The matching count is the number found in the source response before truncation. Live upstream requests have a seven-second overall wait, at most four seconds per network operation and a 10 MB per-response ceiling. The server shares a ten-worker pool and caches successful responses by minute. Station and field queries return at most eight local records per source. Satellite products return up to 64. Upstream pages use bounded subsets and can omit observations in dense areas.

## Source definitions

| ID | Data and screening | Live age limit |
|---|---|---:|
| raws | [NWS RAWS](https://api.weather.gov/stations?state=CA) station observations. Live mode queries the nearest six California stations. Wind and gusts convert from km/h to m/s. See [Field observations](field-observations.md) for station selection, quality flags and source links. The archive records a separate RAWS capture time under raws_retrieved. | 3 hours |
| nfmd | [FEMS fuel samples](https://www.arcgis.com/home/item.html?id=0a03c4b046804a549f772a4ddb189f30), successor to the National Fuel Moisture Database. For live data, require Submitted status, a modification time between sampling and cutoff and the most recent eligible record per site and fuel type. Values are moisture as a percent of dry mass and can exceed 100%. The public mirror can lag substantially. | 24 h for 10-hour fuel, 96 h for 100-hour, 30 days for 1000-hour, otherwise 45 days |
| firms | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/) 24-hour NOAA-20 VIIRS contiguous US and Hawaii feed. Use nominal and high confidence. Acquisition times are UTC and radiative power is MW. The archived 2018 examples also include Suomi NPP. | 24 hours |
| goes | [NOAA GOES-18 ABI](https://noaa-goes18.s3.amazonaws.com/?prefix=ABI-L2-FDCC/) CONUS fire product. Geolocate pixel centers using the product projection. Require DQF 0 with masks 10, 11, 13, 30, 31 and 33 for good, saturated or high-probability fire pixels. Do not require radiative power for a saturated pixel. | 30 minutes |
| glm | [NOAA GOES-18 GLM](https://noaa-goes18.s3.amazonaws.com/?prefix=GLM-L2-LCFA/) quality flag zero. Optical flash energy in joules, using packed unsigned values. The latest available 20-second granule is a snapshot. Optical flashes may be in-cloud. | 30 minutes |
| scar | [CAL FIRE fire perimeters](https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/California_Fire_Perimeters_last_5_years/FeatureServer/1) plus three local [FRAP](https://data.ca.gov/dataset/california-historical-fire-perimeters) generalized final perimeters, © CAL FIRE / FRAP and contributors, CC BY. A point must intersect the polygon. Use containment date for an approximate age. For local day-only data allow one full day before inclusion. | 10 years |
| treatment | [CAL FIRE fuel reduction projects](https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/CMDash_v3_view/FeatureServer/2) polygon intersections with positive treated acreage. Require a past end date and update time. This indicates activity within a project polygon. It cannot establish fuel removal at a specific pixel. | 10 years |
| usgs | [USGS Water Data](https://api.waterdata.usgs.gov/ogcapi/v0/collections/latest-continuous/items) discharge, parameter 00060. Convert ft³/s to m³/s. Readings may be provisional. | 6 hours |
| cdec | [California DWR CDEC](https://cdec.water.ca.gov/) daily snow water equivalent, sensor 3. Convert inches to mm. Use observation date in PST. The included station list covers 25 sites from the daily snow water report. | 72 hours |

## Time and confidence

Each source reports available, empty or unavailable. An empty satellite pass does not certify safe conditions. Clouds and overpass timing limit detection. NOAA products use scan end timestamps. Products with known creation or modification times are filtered by those times as well. Queries with a time offset in `as_of` filter archived rows to measurements observed by that instant. Current data cannot be requested with a historical time. The archive contains revised records and lacks some original publication times, so the filter alone cannot establish forecast skill.

GOES and GLM require a dated cloud object. The service checks scan start, end, production and cloud posting in that order. It verifies object bytes and NetCDF product identity against the listing. It uses the NOAA S3 modification time and single-part ETag, or the public Google Cloud generation, finalization time (creation time if unavailable) and MD5. The displayed `observed_at` is scan end. The `available_at` value is a cloud timestamp. It does not include local processing or human review. The January ABI example ends at 22:03:54.500 UTC and its object became available at 22:04:19.378 UTC.

Add `satellite_processing_seconds` from 0 to 1800 to reserve time after cloud posting. The default is zero. In live mode the service looks for the newest eligible ABI or GLM object still within 30 minutes of scan end at the query minute. An earlier scan can qualify when a later one leaves too little time. In offline mode only the stored samples are available. For the 22:05 UTC example above, 40 seconds preserves the ABI sample and 41 seconds excludes it. This option has no effect on VIIRS or station reports.

The archive includes older records marked `fresh: false` for context. No old records enter live feeds. The `environment` object is empty on untimed archive requests. With a valid timestamp or live request, it may suggest the nearest fresh discharge, snow water and approximate burn age. Check the watershed and elevation before using any nearby gauge. Point intersections with treatment projects cannot be used as automatic nonburnable barriers. Live plant moisture must remain separate from dead fuel moisture. The API leaves ignition and smoke assumptions to the caller.

## Archive and checks

The complete sample metadata lives in `data/environment/snapshot.json` under `_sources`, including direct NOAA object URLs and the source retrieval time. Examples cover the Woolsey, Camp and Yosemite areas. Try 34.230949, −118.791157 for a treatment intersection, 37.889, −119.71 for July 2024 GLM flashes and 34.1408, −118.8062 for the January 2025 ABI fire scene. Records span different dates.

Run `python -m pytest tests/test_environment.py` offline. To replace the sample with new public records run `python -m scripts.environment_snapshot` and restart the API. To add original 2018 VIIRS rows, append `--viirs /path/to/observations.csv` using the v2.4 spatial validation export. The script samples up to 50 nearby VIIRS records around each 2018 replay. Snow station coordinates came from CDEC’s station metadata pages with the station ID shown in `cdec.json`.

For a separate, optional record of wood moisture from DCP stations, see [capture local receipt times](observation-inputs.md#record-wood-moisture-as-it-arrives). The tool retains historical editions and keeps sensor readings separate from field samples.

For perimeter replay, [capture a public WFIGS map](observation-inputs.md#record-a-public-perimeter-as-it-arrives) and pin its edition using the actual local download time. A map can carry an old observation time even when the source edit is recent.
