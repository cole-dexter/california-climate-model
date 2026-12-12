# Wildfire replay sensitivity to grid spacing

Switching from 120 m to 40 m cells reduced the modeled area at hour two by **46% at Camp** and **40% at Woolsey** with mapped elevation and fuels. For the August Complex scenario, the modeled area increased by 11%. These differences describe how the model responds to grid spacing. They do not establish which result better matches an observed fire.

## A matched comparison at hour two

Each row compares two simulations of the same ignition and reconstructed hourly weather over an identical 7.8 km square. All twelve runs stayed inside their grids through hour two. The last column gives the first hourly frame touching an outermost cell, with 120 m first and 40 m second. Later areas can be truncated.

| Event | Landscape | 120 m acres | 40 m acres | Area change | Footprint overlap | First edge contact |
|---|---|---:|---:|---:|---:|---|
| Camp | Analytical | 263.32 | 253.04 | −3.90% | 86.57% | 11 / 11 |
| Camp | Mapped | 526.63 | 286.64 | −45.57% | 43.44% | 3 / 5 |
| Woolsey | Analytical | 206.38 | 170.80 | −17.24% | 71.89% | 4 / 4 |
| Woolsey | Mapped | 338.04 | 203.22 | −39.88% | 54.51% | 3 / 4 |
| August Complex | Analytical | 3.56 | 6.72 | +88.89% | 52.94% | Neither |
| August Complex | Mapped | 64.05 | 71.17 | +11.11% | 80.95% | Neither |

**Interpretation.** The mapped Camp runs differ more than the analytical runs in both area and location. The analytical August increase starts from a single coarse cell, so its large percentage represents only about three acres. August is a single hypothetical ignition within a multi-fire complex. The [agency incident record](https://www.fire.ca.gov/incidents/2020/8/16/august-complex-includes-doe-fire/) starts after this reconstructed weather window. Final incident boundaries cannot validate hourly footprints.

## Method

- Both grids center on the replay point. The coarse grid has 65 × 65 cells, the fine grid 195 × 195. Each coarse cell covers nine fine cells. The experiment disables [automatic expansion](grid-accuracy.md) so the domain stays fixed. It uses 5.5% fuel moisture, ember spotting and the complete bundled hourly weather schedule for each scene. Camp and Woolsey run for 11 elapsed hours, August for seven.
- Analytical runs use the solver's estimated terrain and vegetation. Mapped runs use independently sampled [USGS 3DEP elevation](https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer) and [LANDFIRE 2016 FBFM40 fuels](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2016/LF2016_FBFM40_CONUS/ImageServer). Elevation uses bilinear sampling, fuels nearest neighbor. The 40 m raster comes from the source services. Elevation is modern and the fuel vintage predates the fires. Neither reconstructs conditions at ignition exactly.
- Changing resolution affects ignition-cell area, slope estimates, mapped fuel barriers, travel between cells and the solver's cell-based spotting thresholds. The experiment measures their combined effect. Two spacings cannot establish numerical convergence.
- Both hour-two polygons are rasterized onto the same fine grid. `change_pct` is 100 times the difference in area divided by the 120 m area, calculated before acreage rounding. `overlap_pct` is 100 times the intersection area divided by the union area. It compares model runs only. Both measures are null for missing data, blocked ignitions or contact with the edge by hour two.
- All six bundled mapped grids have complete elevation and recognized fuel coverage. `nonburnable_pct` is the share of cells explicitly classified as nonburnable, including water or developed land. A blocked ignition yields zero modeled surface spread. Any missing or unverified band makes the mapped run unavailable, with null acreage and an empty hourly series. Analytical runs have null raster coverage fields. Coverage describes data availability and says nothing about predictive skill.

## Reproduction

From the project root with the application dependencies installed, these commands run offline. The second exports one GeoJSON feature per cumulative hourly footprint, with Pacific timestamps, modeled acres and boundary warnings. Choose `camp_fire_2018`, `woolsey_fire_2018` or `august_complex_2020`, either terrain mode and either cell size.

```sh
python -c 'from src.fire_risk.resolution_study import resolution_study; import json; print(json.dumps(resolution_study(), indent=2))'
python -m scripts.export_resolution_replay camp_fire_2018 --terrain mapped --cell-size 40 > camp-40m.geojson
python -m pytest -q tests/test_resolution_study.py
```

The [manifest](../data/resolution_study.json) records service URLs, retrieval time, exact bounds and SHA-256 digests of the raw arrays. Coarse samples come from `data/landscape_samples.npz` and fine samples from `data/resolution_study.npz`. The study bypasses live requests and local raster overrides. To refresh the fine archive and both sets of digests from a source checkout with network access, run `python -m scripts.archive_resolution_study`. If the dashboard's coarse samples have been refreshed, repeat this step and review any changes to the regression values.
