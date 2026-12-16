# Hourly hazard outlook

The Hazards view uses the selected site's scenario, replay or forecast timeline. It presents eight experimental screens for the supplied weather. **A low value cannot rule out an emergency.** Follow [National Weather Service warnings](https://www.weather.gov/), [local evacuation instructions](https://www.fire.ca.gov/incidents) and [AirNow](https://www.airnow.gov/) for decisions affecting safety.

These calculations have no regional event calibration. The hourly values indicate the conditions being screened. Their colors express local display thresholds. They cannot be compared as probabilities across different hazards.

## API

`POST /api/v1/hazards/outlook` runs locally. For example, the following request tests rain on a recent steep burn.

```json
{
  "latitude": 39.27497,
  "longitude": -120.70975,
  "source": "Illustrative rain scenario",
  "timeline": [
    {"timestamp": "2023-01-09T08:00:00-08:00", "temperature_c": 5, "precipitation_mm_hr": 14},
    {"timestamp": "2023-01-09T09:00:00-08:00", "temperature_c": 6, "precipitation_mm_hr": 20, "rain_15min_mm": 9}
  ],
  "environment": {
    "burn_age_months": 10,
    "burn_severity_pct": 45,
    "slope_deg": 28,
    "soil_saturation_pct": 80
  }
}
```

Send 1–168 consecutive, offset-aware hourly timestamps. The elapsed hour must be 3,600 seconds, including across daylight-saving changes. Pass a timestamp-only row for a gap. The service accepts extra fields on timeline rows for compatibility with existing weather products. It rejects unknown environment settings, invalid physical ranges, nonfinite values, naive timestamps, nonconsecutive hours and unpaired coordinates. Coordinates are optional and enable the plume track. The source string is a caller label.

Use the same names and units as the point forecast for `temperature_c`, `humidity_pct`, `wind_speed_ms`, `wind_direction_deg`, `precipitation_mm_hr` and `days_since_rain`. Rain represents the hour **ending** at the timestamp. Meteorological direction is where the wind comes from, clockwise from north. Hourly `streamflow_cms`, `lightning_probability_pct`, `ivt_kg_m_s` and `mixing_height_m` override corresponding site settings. Remaining site settings hold for the entire request.

Each `hourly` row contains the timestamp and a `hazards` dictionary. Each indicator carries a value, unit, level, explanation, supporting metrics and missing prerequisites. Missing estimates have a null value and level `unavailable`. The `summary` dictionary returns the first maximum among available values plus the count of available hours. Its timestamp is a diagnostic example if the count is zero. Partial coverage can miss a peak. In the table, cut points are inclusive lower bounds for elevated, high and extreme. Values below the first cut are low.

| Indicator key | Value | Cut points |
|---|---|---|
| `flash_flood` | Maximum forcing ratio | 0.5, 1, 2 |
| `atmospheric_river` | Integrated vapor transport in kg m⁻¹ s⁻¹ | 250, 500, 750 |
| `debris_flow` | Scar-weighted rainfall ratio | 0.5, 1, 2 |
| `heat` | Heat exposure in °C | 32, 38, 43 |
| `overnight_heat` | Overnight minimum temperature in °C | 20, 24, 27 |
| `dry_lightning` | Lightning chance or period thunder proxy under a dry-hour scenario, % | 10, 30, 60 |
| `smoke` | Hourly PM2.5 in µg/m³ | 15, 35, 55 |
| `compound` | Count of simultaneous stressors | 1, 2, 3 |

## Water, terrain and atmospheric rivers

The flood screen compares available liquid water to one-hour and three-hour thresholds. The defaults of 12.7 and 25.4 mm are illustrative. Local values can be supplied as `flash_flood_guidance_1h_mm` and `flash_flood_guidance_3h_mm`. It also considers hourly runoff divided by 6.35 mm and a supplied `streamflow_cms` divided by `bankfull_cms` in m³/s. Supply measurements and thresholds for the same basin. A gauge below bankfull cannot substitute for missing rain. Three-, six- and 24-hour totals require complete windows. No routing, reservoir operations, tidal influences, inundation depth or streamflow extrapolation are included.

- With no snow context, the calculation treats precipitation as liquid. Supplying initial `snow_water_equivalent_mm`, including zero, activates a simple temperature-index store. The default stores all precipitation at or below 0 °C and treats warmer precipitation as rain. For a transition, set `environment.mixed_precipitation` to true. The rain fraction increases linearly from zero at 0 °C to one at 2 °C. The remainder adds to snow before that hour’s melt. Above freezing, melt is capped by the available store and 3 mm of water per positive degree Celsius per day, prorated hourly. Missing temperature or precipitation interrupts the balance. It omits radiation, refreezing and wind redistribution. The optional phase setting is a temperature proxy.
- The [NRCS curve number approach](https://www.nrcs.usda.gov/resources/guides-and-instructions/engineering-handbooks) gives potential retention S = 25400/CN − 254 mm and event runoff Q = max(P − 0.2S, 0)² / (max(P − 0.2S, 0) + S). The site `curve_number` defaults to 75. A heuristic saturation adjustment multiplies S by 1 − `soil_saturation_pct`/100. At full saturation all liquid input runs off. Each hour uses the change in cumulative Q. The event starts with `antecedent_rain_24h_mm` or zero, and resets after 24 dry hours. Missing water input interrupts event runoff until reset. These defaults and saturation adjustment are scenario assumptions.
- The debris screen requires `burn_age_months`, `burn_severity_pct` (basin area burned at moderate or high severity) and `slope_deg`. It counts three factors, age ≤24 months, affected area ≥30% and slope ≥23°. The fraction present multiplies the ratio of peak `rain_15min_mm` in the hour to `debris_threshold_15min_mm` (default 6.35). Zero affected area gives zero. Without burst observations, quartering hourly rain assumes uniform intensity and can severely understate a short burst. `screen_if_concentrated` shows the alternative of all that rain in 15 minutes. This heuristic does not implement USGS basin regression, sediment availability, channel connectivity, runout or downstream exposure. See [USGS postfire assessments](https://www.usgs.gov/programs/landslide-hazards/science/emergency-assessment-post-fire-debris-flow-hazards).
- The atmospheric river screen uses point IVT and counts consecutive sampled hours at or above 250 kg m⁻¹ s⁻¹. The count resets after gaps. The screen cannot infer transport from rain, verify filament geometry or establish a complete landfall duration. Its bands are distinct from the duration-adjusted [Ralph et al. atmospheric river scale](https://doi.org/10.1175/BAMS-D-18-0023.1).

## Heat, dry lightning and compound stress

The heat indicator uses the higher of dry-bulb temperature and the shared [NWS shade heat-index calculation](https://www.wpc.ncep.noaa.gov/html/heatindex_equation.shtml). Missing humidity or temperature over 50 °C triggers an air-temperature-only assessment. Rare temperature and humidity combinations can exceed the useful range of the empirical regression. The indicator excludes sun exposure, exertion, acclimatization and population vulnerability. The overnight screen assigns every nighttime hour the minimum across a **complete** 22:00–06:00 Pacific window, inclusive. It uses 8, 9 or 10 samples across actual clock changes. It looks ahead within the supplied timeline, so do not use a completed observed night to simulate earlier forecast skill. Partial minima remain available in the supporting metrics only.

For an hourly dry-lightning estimate, supply the probability of lightning during that hour for the same footprint. Under a fixed precipitation scenario, the screen retains that probability for <2.54 mm and assigns zero dry-lightning probability otherwise. Wet hours may still have lightning or ignitions. A deterministic hourly wetting threshold misses storm-total rainfall, uncertainty and spatial displacement. No empirical ignition probability is estimated. With a supplied probability of measurable precipitation P and lightning chance L, the metrics also show lower and upper bounds max(0, L − P) and min(L, 100 − P) for lightning without *measurable* precipitation. That is a different event from <2.54 mm. These bounds require comparable definitions, valid hours and areas, without an independence assumption.

Compound stress counts temperature ≥32 °C, sustained wind ≥9 m/s and dryness. Dryness uses a supplied [U.S. Drought Monitor](https://droughtmonitor.unl.edu/About/AbouttheData/DroughtClassification.aspx) `drought_category` of D1 or worse (0 means D0). Without that input, soil saturation ≤20% or, if absent, ≥30 days since rain provides a dry-condition proxy. A limited weather history can truncate dry spells. Neither proxy establishes a drought classification.

## Plume and PM2.5

The model advances one passive parcel from the supplied coordinates by wind speed × 3,600 seconds per step, opposite the reported wind direction on a sphere. Coordinates in each row denote the endpoint after applying that row's wind. Missing wind vectors break the trajectory. The same site's surface winds are applied along the path. Advection alone gives no exposure concentration.

An hourly `pm25_ug_m3` reports ambient concentration, including nonfire sources. Otherwise, the downwind mixed-plume increment is 10⁶ × `smoke_emission_g_s` / (wind speed × `mixing_height_m` × `plume_width_m`). Supply fine-particle mass in g/s and dimensions in metres. Width defaults to 1,000 m. Wind below 1 m/s prevents dispersion calculation. The increment needs `background_pm25_ug_m3` for a total. The service never adds it to ambient PM2.5. This steady mass-balance example omits plume rise, terrain, atmospheric stability, deposition, chemistry and receptor geometry. Its hourly bands are project screens. Use official AQI and NowCast products for health guidance.

## Optional forecast enrichment

`GET /api/v1/hazards/thunder?latitude=34.1408&longitude=-118.8062` retrieves [National Weather Service](https://www.weather.gov/documentation/services-web-api) grid forecasts updated in the preceding 24 hours. The response keeps the start and end of each `probabilityOfThunder` period. The live view uses `thunder_period_pct` only if the period covers the full hour ending at the selected timestamp. Under 2.54 mm of rain, the displayed proxy is the original period percentage. Wetter hours show zero on this screen. An explicit lightning probability takes precedence. The proxy cannot establish hourly strike or ignition odds.

`GET /api/v1/hazards/weather?latitude=34.1408&longitude=-118.8062` requests the current UTC hour and 24 future hours from [Open-Meteo weather](https://open-meteo.com/en/docs) and [CAMS air quality via Open-Meteo](https://open-meteo.com/en/docs/air-quality-api). The two models can have different grid cells and issue times. Values are gridded forecasts. The service checks units, valid times and ranges and joins each field by UTC instant. The dashboard aligns those instants with the live point forecast. Partial feeds omit missing fields and empty hours. A failed provider does not replace the other product. Responses are cached per site in five-minute buckets. The endpoint never substitutes simulation data or estimates lightning probability from precipitation probability.

IVT integrates the **vector** of specific humidity times horizontal wind from surface pressure to 300 hPa. Surface inputs are 2 m temperature and relative humidity with 10 m wind. The pressure grid runs from 1,000 to 900 hPa in 25 hPa steps, then to 300 hPa in 50 hPa steps. Underground levels are excluded. Missing required layers suppress IVT only. Vapor pressure e in hPa is RH/100 × 6.112 exp(17.67T/(T+243.5)), with T in °C. Specific humidity is 0.622e/(p − 0.378e). The trapezoidal integral uses pressure differences in Pa divided by 9.80665 m/s², then takes vector magnitude. The finite vertical grid, near-surface approximation and water-based saturation formula contribute uncertainty. Forecast boundary layer height approximates mixing depth.

## Regression observations

`python -m pytest tests/test_hazards.py` exercises missing data, offsets, daylight saving time, water conservation, scar sensitivity, advection, humidity integration and provider outages. The small `data/hazards/station_checks.csv` excerpt uses [Iowa Environmental Mesonet ASOS reports](https://mesonet.agron.iastate.edu/request/download.phtml) and [NCEI minute records](https://mesonet.agron.iastate.edu/request/asos/1min.phtml) from the independent v2.4 checks.

- The September 1–9, 2022 heat episode includes 135 routine readings from SMF, SFO, FAT, RAL and LAX matched within 15 minutes of 06:00, 15:00 and 21:00 PDT. Maximum temperature was 46.11 °C and five samples reached 43 °C. These isolated observations lack humidity and each runs independently.
- Blue Canyon BLU, January 9, 2023, contains six hours ending 06:00–11:00 PST. The routine gauge resets at :52. Subtracting the earliest eight minutes and adding the next eight from minute increments aligns each reporting hour. The six-hour sum is 34.544 mm. Early maintenance flags and gauge exposure limit interpretation. No IVT is inferred from these rain observations.

These tests check calculation behavior on observed inputs. They do not establish event-prediction accuracy. Blank fields are unavailable. Air temperature uses °C, RH uses percent and precipitation uses mm per ending hour.

The underlying reports can be retrieved from the [2022 station query](https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=SMF&station=SFO&station=FAT&station=RAL&station=LAX&data=tmpf&year1=2022&month1=8&day1=22&year2=2022&month2=9&day2=20&tz=Etc%2FUTC&format=onlycomma&latlon=yes&elev=yes&missing=M&trace=T&direct=no&report_type=3), [2023 Blue Canyon minute data](https://mesonet.agron.iastate.edu/cgi-bin/request/asos1min.py?station=BLU&vars=tmpf&vars=dwpf&vars=sknt&vars=drct&vars=gust_sknt&vars=precip&sts=2023-01-09T11:53Z&ets=2023-01-09T20:01Z&sample=1min&what=download&tz=UTC) and [2023 routine reports](https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=BLU&data=all&year1=2023&month1=1&day1=9&year2=2023&month2=1&day2=10&tz=Etc%2FUTC&format=onlycomma&latlon=yes&elev=yes&missing=M&trace=T&direct=no&report_type=3). The verification uses station reports only as inputs. The illustrative site settings above have no connection to Blue Canyon's actual burn history.
