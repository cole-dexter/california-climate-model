# Opening an exported study

In **Workstation**, choose **Import study** and open a JSON file from **Export study**. This works even when current weather is unavailable. The reader accepts Observatory study format `california-observatory-study/1` from both 3.0 and 3.5. Single-layer GeoJSON files, hazard exports and locally saved run summaries use other formats.

- **Review offline.** Once the dashboard is loaded, opening and playing a file reads its stored hourly weather and hazard levels locally. The original area, model settings, uncertainty range when present, and grid clipping warning stay tied to the exported hour. The unit toggle determines how values are displayed. Closing the reader leaves the current analysis in place.
- **Rerun with stored weather** sends the original spread inputs to the running solver. This includes location and any added ignitions or fuel breaks. A 2D run uses its stored weather schedule. Monte Carlo and ellipse runs use the original selected hour. This action requires the server. The result appears separately from the saved area. A solver update or changes in terrain and fuel availability can alter the answer. Weather-only replays have no spread calculation.
- **Load controls** restores the original selected hour, site or replay, and model settings in the workstation. The app uses its current data and models, so live weather can also change. Neither action modifies the file.

## File checks and limits

Files must be nonempty and no larger than 16 MiB. The reader checks the format, units, location, available controls, consecutive hourly measurements, hazard timestamps and the saved result against its model output. New exports include the request in `spread_request`. The reader constructs the request independently from checked values and compares it with the saved one. Version 3.0 files omit this field and use the older defaults with all five optional 3.5 physics and solver switches off.

The reader ignores external links and map geometries. It never follows a URL supplied by a file. A rerun sends only reconstructed model inputs to a fixed application endpoint. Validation checks internal consistency and cannot establish file authenticity or forecast accuracy. Treat study files as research material and consider the included coordinates before sharing.
