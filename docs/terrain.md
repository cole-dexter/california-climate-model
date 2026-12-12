# Terrain and atmosphere

Open **Terrain** at `/dashboard/?view=terrain` to examine a 7.8 km square around the selected point. Drag to rotate and tilt, or use the arrow keys with the canvas focused. Home resets the camera. Tap a cell to read its elevation, grouped fuel class and offset from the center. Recenter restores the original inspection point. Sampling a cell leaves the weather location unchanged.

- **Elevation** uses hillshading and contours. The color ramp spans the tile’s measured range. The initial view stretches heights threefold. Set the vertical scale to 1× for true proportions, or select the overhead view to examine the footprint.
- **Fuels** shows the solver’s grouped LANDFIRE fuel classes. Nonburnable is a mapped class. Nearby structures and other hazards can still be at risk.
- **Coverage** shows the availability of both inputs at each cell. Missing elevations leave gaps in the elevation surface. Where heights are missing, the other layers use a flat base to show data availability. Coverage percentages describe the fraction of valid input cells. They provide no statistical confidence estimate for forecasts.

The weather clock uses the same simulation, live series or replay as the map. Wind streaks travel downwind from the reported meteorological bearing. They repeat one point vector across the surface, with illustrative motion and vertical placement. Terrain does not steer them. Reduced-motion preferences keep the streaks stationary. Missing weather disables wind and playback. Missing terrain leaves the weather series accessible.

## Data contract

`GET /api/v1/terrain/{latitude}/{longitude}?year=2025` returns 65 × 65 cells at 120 m spacing. The two arrays are flat, ordered west to east within rows from north to south. Array index 2112 is the requested center. Elevations in `elevation_m` are meters rounded to one decimal place. Each `fuel` value indexes that response’s `fuel_classes`. Null marks a missing input. A valid request without mapped data returns `status: "unavailable"` and null arrays.

The default point has an archived 2025 tile. Wildfire replays request 2016 fuels to avoid using later fuel maps. USGS 3DEP elevation represents modern terrain for both vintages. For archive locations, source links and local GeoTIFF configuration, see [Terrain, fuels and final fire boundaries](landscape.md).
