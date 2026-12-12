# Observed fire progression

The replay compares the spread grid with six [NIFC GeoMAC 2018 maps](https://www.arcgis.com/home/item.html?id=e51384680f7e47bf9a93c8b61e83bdfc) from two incidents. It also checks the Camp Fire against photographic evidence from [NIST TN 2135, Appendix F](https://doi.org/10.18434/mds2-2954). This is a retrospective check. The maps are provisional, and neither dataset establishes precise fire arrival times.

## What the replay found

The Camp Fire simulation missed most of the mapped fire. Its standard footprint covered 2,491 acres at the last comparison, against 109,503 acres on the infrared map. For Woolsey, the terrain variant improved final overlap but reduced overlap at both earlier updates. This evidence does not support a general accuracy improvement.

The table reports intersection over union (IoU) as a fraction. Higher is better. Local times use Pacific Standard Time in November 2018.

| Incident and map date | Time | GeoMAC ID | Method | GIS acres | Radial | Standard | Terrain | Ensemble |
|---|---|---:|---|---:|---:|---:|---:|---:|
| Camp, Nov 8 | 17:54 | 1052 | Infrared | 54,586 | .0016 | .0016 | .0016 | .0016 |
| Camp, Nov 9 | 00:00 | 1053 | Mixed | 70,454 | .0063 | .0037 | .0038 | .0038 |
| Camp, Nov 9 | 19:02 | 5761 | Infrared | 109,503 | .0121 | .0072 | .0064 | .0080 |
| Woolsey, Nov 9 | 17:46 | 1305 | Mixed | 9,478 | .1285 | .2665 | .1633 | .2528 |
| Woolsey, Nov 9 | 18:32 | 1281 | Mixed | 19,392 | .0994 | .2349 | .1730 | .2219 |
| Woolsey, Nov 9 | 21:50 | 5760 | Infrared | 89,650 | .1205 | .2917 | .3709 | .2274 |

At the last Camp map the ensemble Brier score was 0.08379. Assigning zero probability everywhere gave 0.08367. Inside the mapped perimeter the ensemble’s mean squared error was 0.98889. Thousands of unburned cells can hide missed fire. At the last Woolsey map, the corresponding scores were 0.05481 for the ensemble, 0.07539 for the zero forecast and 0.68724 for error inside the map.

## How to interpret the evidence

- The [GeoMAC field definition](https://www.arcgis.com/sharing/rest/content/items/e51384680f7e47bf9a93c8b61e83bdfc/info/metadata/metadata.xml) gives **local map creation time** for `perimeterdatetime`. The builder reads the wall-clock components of the ArcGIS epoch field as Pacific local time. The map may incorporate earlier field observations. The midnight Camp timestamp may have only date precision. Both mixed-method Woolsey maps exclude the assumed ignition cell. Their apparent rapid growth could reflect changes in coverage.
- These are the earliest three maps in the agency service for each incident. GeoMAC warns that the host unit provides the official final boundaries. The [final perimeter layer](landscape.md) is separate. This experiment uses neither the final boundaries nor the stored benchmark acreage to drive growth.
- A cell qualifies for a mapped arrival interval if it was outside all earlier maps and appears in the next map and every later one. Exclude the one-cell band around earlier and subsequent boundaries, using all eight neighbors. A modeled arrival before or at the previous map is early. Entry by the next map is in the interval. No entry by that time is a miss. These classifications concern when the map first included a cell. Mappings can change independently of fire.
- The all-map diagnostic has 178 qualifying cells for Camp and 587 for Woolsey. The stricter `infrared_arrival` comparison drops mixed-method, suspicious midnight, missing-ignition and clipped maps. All four models missed the 264 newly mapped interior cells between the two Camp infrared maps. Woolsey has only one qualifying map, so there is no infrared-only arrival comparison.
- NIST records positive evidence of a spot fire by a given time. Filtering for type S, photo-derived time and location, a zero-minute observation window and no residual-fire flag retains 30 records. The earliest report in each of 19 distinct 600 m cells counts once. None of the four models reached those cells by report time at the chosen thresholds. Location estimates, secondary ignitions, historical weather and coarse fuels limit interpretation. A photo does not establish actual ignition time or absence elsewhere.
- The [NIST workbook](https://data.nist.gov/od/ds/mds2-2954/NIST%20TN%202135%20Appendix%20F%20Fire%20Spread%20Data.xlsx) stores the dates as November 8–9, 2021. NIST identifies the incident as November 2018. The importer explicitly takes the recorded month, day and local clock time and uses the documented incident year. It checks the workbook SHA-256 before applying that convention. Sheet names and row numbers accompany each location. See the [NIST public data license](https://www.nist.gov/open/license).


## Reading the boundary

In **Evidence → Fire progression**, select **Show edge uncertainty** to highlight the one-cell band on both sides of the mapped outline. The yellow cells are exactly the valid cells excluded in the second overlap and Brier calculation. The exported GeoJSON identifies them as `mapping_band`. This sensitivity check makes the effect of a coarsely mapped edge visible. It cannot quantify the actual mapping error or establish a confidence level.

## Reproducible setup

The two runs start at the original replay coordinates using CAL FIRE’s listed start times for [Camp](https://www.fire.ca.gov/incidents/2018/11/8/camp-fire) and [Woolsey](https://www.fire.ca.gov/incidents/2018/11/8/woolsey-fire). The Camp start at 06:33 follows some early NIST reports. Woolsey starts at 14:24. Both are approximations.

At each elapsed hour, the two deterministic grids use the latest routine [IEM METAR](https://mesonet.agron.iastate.edu/request/download.phtml) from the previous 60 minutes including that instant. Oroville Airport (OVE) is 38.95 km from the Camp location. Van Nuys (VNY) is 19.68 km from Woolsey and some readings carry a maintenance indicator. Wind speed at OVE was only 3.60 m/s at model start. Airport winds can differ substantially from the fire environment.

The 121 × 121 lattice covers 72.6 km per side with local geographic spacing as in the solver. The archive includes [USGS 3DEP and LANDFIRE 2016 FBFM40](landscape.md). The 1,217 Woolsey fuel cells lacking coverage form a barrier and are excluded from scores. No domain expansion, adaptive resolution or observed perimeter seeding occurs. A single 600 m cell represents about 89 acres.

| Model | Definition |
|---|---|
| Radial baseline | Assign standard grid arrival times in increasing order of distance from the start, breaking ties in row-major order. This controls for predicted area and tests spatial allocation. |
| Standard grid | The 2D solver with the hourly station sequence, 6% starting fuel moisture and default spotting. |
| Terrain | Same inputs with dynamic moisture, terrain-adjusted wind and physical spotting enabled. |
| Ensemble | The existing 32-member Monte Carlo run with seed 42. Each member perturbs initial weather and holds it fixed. The 50% threshold defines the footprint. The same seed is reused at each map and photo time. |

GeoMAC polygons are downloaded in WGS84 to six decimal places, repaired and simplified with a 0.0001° tolerance before rasterization at cell centers. A mapped polygon can contain unburned islands or exclude scattered spots. IoU divides common cells by the union. Precision divides common cells by predicted cells and recall divides by mapped cells. Brier score averages squared error between the full ensemble probability and binary map membership. Deterministic models contribute zero or one. The sensitivity fields prefixed `interior_` omit both sides of a one-cell map boundary band. Raw GIS acreage may differ from rasterized acreage.

### Running the study

- `GET /api/v1/validation/perimeters` returns results, quality flags and data links.
- `GET /api/v1/validation/perimeters/camp_fire_2018` and `GET /api/v1/validation/perimeters/woolsey_fire_2018` return GeoJSON. Select polygons by `object_id` and `model`. NIST point features carry their own report times and modeled arrival information.
- `python -m pytest tests/test_perimeter_validation.py` verifies registration, time alignment, denominator handling and data integrity without network access.
- To refresh [the inputs](../data/progression/manifest.json), install openpyxl and Shapely 2.1 or newer in the project environment and run `python -m scripts.archive_progression` from the repository root. The online builder downloads public data. The runtime reads only the bundled files.
