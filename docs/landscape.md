# Terrain, fuels and final fire boundaries

## Using the data

Set `use_landscape: true` in a request to `POST /api/v1/fire-risk/spread-2d` or `POST /api/v1/fire-risk/monte-carlo`. Use `landscape_year: 2016` for the 2018 and 2020 replays to avoid incorporating post-fire fuels. The default fuel vintage is 2025. The elevation service provides modern terrain for both vintages. Leave the option off to use the analytical model alone.

`GET /api/v1/landscape/summary/39.8103/-121.4358?year=2016&cell_size_m=120&grid_radius_cells=32` previews coverage without computing spread. Both spread endpoints also return a `landscape` summary with per-layer coverage, source, ignition elevation and burnability where known.

- **Available** means the elevation and fuel grids cover every cell.
- **Partial** means some cells use analytical estimates. **Unavailable** means both grids are missing. The solver fills only missing inputs with analytical estimates.
- **Nonburnable** is a known fuel classification. For example, LANDFIRE maps the default Malibu point to developed land (91). A nonburnable ignition yields zero modeled surface spread. That result says nothing about actual risk to homes or people.

## Sources and limitations

[USGS 3DEP](https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer) provides bare-earth elevation in meters. [LANDFIRE](https://www.landfire.gov/) provides the [2016](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2016/LF2016_FBFM40_CONUS/ImageServer) and [2025](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2025/LF2025_FBFM40_CONUS/ImageServer) Scott & Burgan FBFM40 rasters. The optional dominant vegetation label is the most frequent [2025 Existing Vegetation Type](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2025/LF2025_EVT_CONUS/ImageServer) across sampled cells. It uses the [USGS class labels](https://landfire.gov/sites/default/files/CSV/LF2025/LF2025_EVT.csv) and is omitted for 2016.

Raw north-up tiles use bilinear elevation and nearest-neighbor fuel classes at the solver spacing. FBFM40 is grouped into the solver’s six representative fuel families. Codes 91, 92, 93, 98 and 99 are mapped nonburnable. The exact crosswalk is in [landscape.py](../src/data_ingestion/landscape.py). This simplification loses within-family variation. LANDFIRE products support landscape-scale analysis. Individual pixels, approximate model boundaries and weather scenarios are unsuitable for parcel assessments or operational safety decisions.

## Offline operation

Local single-band GeoTIFFs with a CRS and correct NoData values take precedence. Set the following process environment variables as needed. Fuel and vegetation rasters must contain integer class codes. The DEM must be in meters. Use the literal `{year}` placeholder to select a vintage per request.

```sh
export LANDSCAPE_DEM_PATH=/data/dem.tif
export LANDSCAPE_FBFM40_PATH='/data/LF{year}_FBFM40.tif'
export LANDSCAPE_EVT_PATH='/data/LF{year}_EVT.tif'
export LANDSCAPE_OFFLINE=1
```

Without a local path, the backend first looks for an exact archived grid. The repository includes the default Malibu point and three wildfire replay locations at the dashboard’s 65 × 65 (120 m) and 57 × 57 (150 m) settings. The archive distinguishes vintage, dimension and bounds. Elsewhere, the backend requests USGS exports unless offline. Requests use the live data timeout and cache up to 64 successful bands per process. Cold elevation exports may exceed the default eight seconds. Increase `LIVE_DATA_TIMEOUT_SECONDS` to 20 if this happens regularly. Local files invalidate on modification. A failed request can be retried.

## Observed perimeters

`GET /api/v1/landscape/perimeter/{event_id}` returns a final GeoJSON boundary for `camp_fire_2018`, `woolsey_fire_2018` or `august_complex_2020`. The date is the agency’s recorded containment date. The boundary stays fixed throughout playback. The modeled rings show the initial hours of an event and may be clipped by the simulation grid. Comparing them directly to the final area cannot measure hourly forecast accuracy.

Boundary data © CAL FIRE / FRAP and contributors, [California Historical Fire Perimeters](https://data.ca.gov/dataset/california-historical-fire-perimeters), [Creative Commons Attribution](https://www.opendefinition.org/licenses/cc-by). The [agency service](https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/California_Historic_Fire_Perimeters/FeatureServer/0) supplied three records selected by year, fire name and unit. We repaired invalid rings, simplified geometry with a 0.00065° tolerance and rounded coordinates to five decimals. Reported GIS acreage is preserved and may differ from incident reports. CAL FIRE provides no warranty of accuracy.

To refresh the extracts, install Shapely 2.1 or later alongside the application dependencies and run `python -m scripts.build_landscape` from the repository root. The script requests public USGS, LANDFIRE and California archives and replaces the three bundled landscape files. Review the resulting changes and run `python -m pytest tests/test_landscape.py` before publishing a new archive.
