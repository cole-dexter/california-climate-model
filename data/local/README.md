# California local discovery outlook • CA-NBS-1

These are runtime assets. The target is at least one qualifying wildfire **discovery record** in a 20 km California Albers square over a specified 24 hours. The event can follow ignition by hours or days. There is no model for the probability of a structure burning or for when a family should evacuate. The software does not send notifications based on these probabilities.

| File | Contents | Interpretation |
| --- | --- | --- |
| `ca_nbs.json` | Two boosted tree ensembles, rate calibration, hourly shares, station metadata and grid digest | Calendar plus geography and history, with and without forecast weather |
| `ca_grid.npz` | 1,157 reference squares and their 1 km context | The per-cell percentile ranks expected report concentration **within that square**. A high rank in a quiet area can still mean very few reports. |
| `ca_surface.npz` | Scenario inputs in chunks on a 250 m grid, fuel families and elevation in 5 m steps | Historical fuel and sampled terrain. It misses recent burns, new construction, fine breaks and current moisture. |

## How the estimates are made

1. The frame is EPSG:3310. Its southwest origin is (−400,000 m, −700,000 m). A 1 km cell is included when it touches the 2020 California outline. This approximate mask includes some water and border areas. A square at the edge can have only a few mapped cells.
2. The reference model uses location, land, previous reports, local calendar and time of day. Both models use historical features from 2021–22, fit on 2023–24 and calibrate the total rate on 2025. Late December cutoffs and inventory edit dates separate these stages. No address list is included. Reporting practices, development, weather forecast versions and fuels can change.
3. The second model also uses NOAA 06 UTC station guidance, including dryness, wind, temperature, precipitation and thunder. Training alternates first- and second-day guidance. A fixed nearest station must have valid data and be within 60 km of the square center. Conditions can differ sharply across a mountain range. Unavailable guidance leaves a gap.
4. Each model estimates eight three-hour rates starting at 12 UTC. A complementary log-log calibration adjusts their sum. The display divides each adjusted rate among its three hours in historical proportions. The 24-hour probability is one minus the exponential of the negative sum of rates. Individual hourly probabilities do not add to the daily probability. A rolling display may combine two forecast days. Its skill can differ from the fixed daily forecast.
5. A separate fitted spatial distribution uses static terrain, grouped fuel, major roads and historical report density to rank cells. It is **conditional on the parent square**. Ranks use midpoint percentiles for ties and are rounded to whole numbers. A value of 255 means outside the mask. A rank of 90 does not mean a 90% chance. Access and reporting density can influence this pattern.
6. The conditional spread demonstration uses a separate historical surface. A simulation may reach a cell even when no fire has been reported. An absence of simulated arrivals cannot establish safety.

## Sources and credits

- [NIFC WFIGS incident locations](https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0) for reported wildfire discoveries. Counts use valid nonquarantined wildfire records in California. They do not cover every ignition.
- [NOAA National Blend of Models](https://registry.opendata.aws/noaa-nbm/) NBS station guidance on AWS and [Iowa Environmental Mesonet CA ASOS](https://mesonet.agron.iastate.edu/geojson/network/CA_ASOS.geojson) station catalog. Object modification, receipt and prediction times have different meanings.
- [US Census Bureau 2020 California primary and secondary roads](https://www2.census.gov/geo/tiger/TIGER2020/PRISECROADS/tl_2020_06_prisecroads.zip) and [state boundaries](https://www2.census.gov/geo/tiger/GENZ2020/shp/cb_2020_us_state_500k.zip). A mapped road indicates only that the sampled road layer intersects a cell.
- [LANDFIRE LF 2016 FBFM40](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2016/LF2016_FBFM40_CONUS/ImageServer), US Department of the Interior and USDA Forest Service. Nearest-neighbor samples grouped into broad classes. Ties are displayed as unknown.
- [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) via AWS Open Data, zoom 8 GeoTIFF samples. Elevation sources include [USGS 3DEP and other contributors](https://github.com/tilezen/joerd/blob/master/docs/attribution.md). A 250 m grid spacing does not imply independent 250 m measurements.

Application code checks the model, grid and scenario surface digests before use. No agency endorses these estimates. Follow official local fire, weather and evacuation information.
