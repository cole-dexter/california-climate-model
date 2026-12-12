# California county climate history

The dashboard reads an offline archive for all 58 California counties. The county and year selectors update a statewide anomaly map, trend chart and table. Temperature and precipitation are county values. Atmospheric drying is a regional fire-weather indicator. Choose a neighboring county manually near boundaries or when exploring the coast.

`GET /api/v1/history/counties` returns the complete archive. Add a five-digit California FIPS code to limit the result, for example `/api/v1/history/counties?fips=06037` for Los Angeles. A missing archive or incomplete baseline returns HTTP 503. The API caches the archive in each worker. Restart the API after updating data.

## Measurement and interpretation

The data file covers complete calendar years from 1991 through 2025. For each metric, the normal is the arithmetic mean of the 30 annual records for 1991–2020. An anomaly is the annual value minus that normal. A trend is the least-squares slope over all years multiplied by ten. These descriptive slopes have no significance test. Temperature differences in °F scale by 1.8 without an offset.

| API field | Source and method |
| --- | --- |
| `temperature_c` | [NOAA NCEI nClimDiv](https://www.ncei.noaa.gov/pub/data/cirs/climdiv/county-readme.txt), county mean of 12 monthly mean temperatures, converted from °F. |
| `precipitation_mm` | NOAA nClimDiv, sum of 12 monthly county precipitation totals, converted from inches. |
| `high_vpd_days` | Annual count of local calendar days with maximum vapor pressure deficit ≥ 3 kPa at one ERA5 grid location. |
| `reference`, `era5_cell`, `climate_division` | FIPS of the reference county, returned cell center in latitude/longitude order, and [NOAA climate division](https://www.ncei.noaa.gov/pub/data/cirs/climdiv/county-to-climdivs.txt). |
| `rings` | Simplified exterior boundaries in longitude/latitude order from [U.S. Census Bureau 2024 cartographic boundaries](https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_county_500k.zip). These are approximate outlines for display. |

NOAA county values use area-weighted gridded station estimates. The archive uses the December 7, 2026 nClimDiv release. NOAA can revise recent years.

The packaged vapor pressure deficit (VPD) network uses 49 ERA5 grid cells for 58 counties. Each query starts at the centroid of the largest land polygon or an interior point if the centroid is outside. Open-Meteo selects the actual grid cell. With the archive provider's rate limit, nine counties share the nearest reference county in the same NOAA climate division. San Benito, San Mateo, Santa Clara, Sierra, Sonoma, Stanislaus, Ventura, Yolo and Yuba use shared references. The largest center-to-center distance is about 78 km, between Ventura and Los Angeles. The dashboard identifies each reference county and cell. Mountain and coastal conditions can vary sharply within one grid cell.

A higher number of high-VPD days suggests more frequent atmospheric drying. The 3 kPa cutoff is an exploratory threshold. It does not count wildfires or official warnings. This series ignores wind, ignition, vegetation and fuel moisture.

The archive contains modified Copernicus Climate Change Service information from ERA5 via [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We aggregate daily maximum VPD to annual counts. Neither the European Commission nor ECMWF is responsible for any use that may be made of these data.

## Refreshing the archive

The packaged data needs no runtime API key or additional Python dependencies. To rebuild, use a separate environment for the two geography tools and select the current [NOAA file date](https://www.ncei.noaa.gov/pub/data/cirs/climdiv/procdate.txt). NOAA rotates old releases. Use cached inputs to reproduce a retired release.

```bash
python3 -m venv /tmp/history-build
/tmp/history-build/bin/pip install 'shapely>=2.1' 'pyshp>=3'
/tmp/history-build/bin/python scripts/build_county_history.py /tmp/history-cache \
    --version 20261207 --through 2025
```

Pass `--individual-sites` to request the centroid of every county instead of the packaged reference network. A full refresh with this flag can exceed one hour of the free API quota. Use only completed calendar years. Check the [Open-Meteo usage limits](https://open-meteo.com/en/pricing) before refreshing. Each long series has a higher request weight. The builder spaces requests apart, retains successful downloads in the cache and writes the final snapshot only after validating every input. In case of rate limiting, rerun with the same cache once quota has replenished. After rebuilding, verify the new release against [NOAA Climate at a Glance](https://www.ncei.noaa.gov/access/monitoring/climate-at-a-glance/county/time-series) and run `python -m pytest tests/test_county_history.py` in the main project environment.
