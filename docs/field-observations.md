# Nearby weather and satellite evidence

In **Evidence → Field observations**, the cross marks the location selected on the map. Choose an observation on the map or in the distance-sorted list. Teal circles mark Remote Automated Weather Stations (RAWS), blue squares mark mountain SNOTEL sensors, and orange diamonds mark VIIRS thermal detections. The white ring identifies the selected record. The outer dashed circle is the search radius. The inner circle is half that distance. Elevation, wind and temperature follow the dashboard units.

The local map uses an azimuthal equidistant projection centered on the selected location with simplified U.S. Census 2010 county and California outlines. The API uses great-circle distances. The search can include nearby satellite pixels across state lines. Weather stations are limited to California.

**Archive** uses one fixed offline sample. The filter and displayed ages use its capture time. **Live feeds** queries the public providers and uses the query time. A recent observation can still differ sharply from conditions at the selected location, especially across a ridgeline. The view is independent of simulations and replays. These records do not change model inputs.

## Inspect or refresh

```sh
curl 'http://localhost:8000/api/v1/field-observations?latitude=39.2&longitude=-120.2&radius_km=75'
curl 'http://localhost:8000/api/v1/field-observations?latitude=34.1408&longitude=-118.8062&live=true'
python -m pytest tests/test_field_observations.py
python -m scripts.archive_field_observations
```

The last command replaces the offline sample after all five feeds respond and both station networks return timely observations. No API keys are required. The saved [archive](../data/field_observations/archive.json) contains the retrieval times, exact query URLs and normalized records. It is a snapshot of rotating feeds, so repeating the request later will produce different records. The December 12, 2026 UTC sample contains 127 RAWS stations, 36 SNOTEL stations, 122 NOAA-20 detections and 78 NOAA-21 detections across the search region. The Suomi NPP feed returned only its CSV header. These counts represent station reports and satellite pixels, not counts of wildfires.

The [station catalogue](../data/field_observations/stations.json) comes from the December 12, 2026 UTC NWS station listing. Follow its pagination links and retain the 464 California features with provider RAWS. Station IDs, names and coordinates come from that catalogue. The archive samples every fifth ID and adds nearby stations around Malibu, Paradise, Yosemite and Lake Tahoe. Each RAWS record links to the NWS observation endpoint. Stations may supply partial readings. Live queries use a five-second station deadline and can omit unavailable stations.

The endpoint accepts latitude 32–42.2, longitude −125 to −113.8 and radius 1–100 km (default 75). The download includes coordinates, provider IDs, UTC timestamps, ages in minutes and distances in kilometers. **Feed status & sources** shows retrieval times, screening windows and links to the current products. Source results distinguish available, empty, stale and unavailable. One outage does not discard other sources. Live queries never substitute the archive. The server allows seven seconds overall, four seconds per network operation and 10 MB per response. Successful station and statewide downloads share five-minute cache buckets, and SNOTEL metadata shares daily buckets. Each network returns up to 80 nearest stations. Each satellite returns up to 160 nearest detections. The source fields `matching` and `count` distinguish eligible and returned counts.

## Measurements and limits

| Provider | Maximum age | Screening and units |
|---|---:|---|
| [NWS RAWS](https://api.weather.gov/stations?state=CA) | 3 h | California stations classified as RAWS by the National Weather Service. Check the nearest six in live mode. Screen temperature (°C), relative humidity (%), elevation (m), wind direction and wind and gust speed (km/h converted to m/s) separately. Keep quality flags V, S, C and G. |
| [USDA NRCS AWDB](https://wcc.sc.egov.usda.gov/awdbRestApi/swagger-ui/index.html) | 4 h | California SNOTEL hourly observed air temperature (TOBS) in °F. Match station triplets to [station metadata](https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/stations?stationTriplets=*:CA:SNTL). Use each station’s fixed dataTimeZone before converting to UTC, including during daylight saving time. Only the latest eligible reading is shown. |
| [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/active_fire/) | 24 h | Collection 2 VIIRS regional near-real-time CSVs from NOAA-20, NOAA-21 and Suomi NPP. Retain nominal and high confidence detections and exclude nonvegetation classifications where supplied. Exact duplicate coordinates in one acquisition on one spacecraft count once. Scan and track are pixel dimensions in km. Fire radiative power is in MW. |

**A detection identifies heat in a satellite pixel.** It cannot establish ignition time, burned area, fire perimeter or whether a wildfire is present. Industrial sites can appear in the data. A pass can be delayed or obscured by clouds. Multiple spacecraft can detect the same heat source. Use official local alerts for safety decisions. Acquisition and retrieval times do not establish the original publication time for forecast verification.

Satellite data credit goes to NASA's Fire Information for Resource Management System (FIRMS), part of NASA's Earth Observing System Data and Information System (EOSDIS).
