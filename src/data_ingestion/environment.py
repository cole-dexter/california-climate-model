"""Public environmental observations. No forecast values or invented fallback records."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any
from xml.etree import ElementTree

import httpx

from ..utils.config import config

UTC = timezone.utc
PST = timezone(timedelta(hours=-8))  # CDEC reports in Pacific standard time year-round
S3 = "https://noaa-goes18.s3.amazonaws.com/"
FIRMS = "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_USA_contiguous_and_Hawaii_24h.csv"
USGS = "https://api.waterdata.usgs.gov/ogcapi/v0/collections/latest-continuous/items"
CDEC = "https://cdec.water.ca.gov/dynamicapp/req/CSVDataServlet"
ARC = {
    "nfmd": "https://services.arcgis.com/BLN4oKB0N1YSgvY8/arcgis/rest/services/FEMS_-_Fuel_Moisture_Data_view/FeatureServer/0",
    "scar": "https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/California_Fire_Perimeters_last_5_years/FeatureServer/1",
    "treatment": "https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/CMDash_v3_view/FeatureServer/2",
}
# Name, public source and maximum age for a current result in hours.
SOURCES = {
    "raws": ("NWS RAWS", "https://api.weather.gov/stations?state=CA", 3),
    "nfmd": ("FEMS fuel samples (NFMD successor)", ARC["nfmd"], 24 * 45),
    "firms": ("NASA FIRMS VIIRS", FIRMS, 24),
    "goes": ("GOES-18 ABI fire", S3 + "?prefix=ABI-L2-FDCC/", 0.5),
    "glm": ("GOES-18 GLM lightning", S3 + "?prefix=GLM-L2-LCFA/", 0.5),
    "scar": ("CAL FIRE burn scars", ARC["scar"], 24 * 365 * 10),
    "treatment": ("CAL FIRE fuel treatments", ARC["treatment"], 24 * 365 * 10),
    "usgs": ("USGS streamflow", USGS, 6),
    "cdec": ("CDEC snow water", CDEC, 72),
}
_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="observations")
Row = dict[str, Any]


def _instant(text: str) -> datetime:
    # Python 3.10 accepts only 3 or 6 fractional digits. NOAA writes tenths.
    text = re.sub(r"\.(\d{1,9})(?=Z|[+-])", lambda m: "." + m.group(1).ljust(6, "0")[:6], text)
    stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("A time offset is required")
    return stamp.astimezone(UTC)


def _epoch(milliseconds):
    return datetime.fromtimestamp(float(milliseconds) / 1000, tz=UTC)


def _km(a, b, c, d):
    h = (
        math.sin(math.radians(c - a) / 2) ** 2
        + math.cos(math.radians(a)) * math.cos(math.radians(c)) * math.sin(math.radians(d - b) / 2) ** 2
    )
    return 12742.0176 * math.asin(math.sqrt(min(1, h)))


def _row(source, site, lat, lon, stamp, **values):
    return dict(
        source=source,
        site=str(site)[:120],
        latitude=round(float(lat), 6),
        longitude=round(float(lon), 6),
        observed_at=stamp.astimezone(UTC).isoformat(),
        values=values,
    )


def _read(url, **params):
    # All upstream URLs are constants, including the S3 host. Limit decoded size.
    with httpx.stream("GET", url, params=params, timeout=min(config.live_data_timeout_seconds, 4.0)) as response:
        response.raise_for_status()
        buf = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(buf) + len(chunk) > 10_000_000:
                raise ValueError("Source response exceeds the byte limit")
            buf.extend(chunk)
        return bytes(buf)


def _box(lat, lon, radius):
    dy = radius / 110
    dx = dy / math.cos(math.radians(lat + dy))
    return ",".join(f"{v:.6f}" for v in (lon - dx, lat - dy, lon + dx, lat + dy))


_RAWS_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nws-raws")


def _raws_record(data, site, location):
    """The NWS station catalogue gives more precise coordinates than the observation endpoint."""
    report = data["properties"]
    if report["stationId"] != site:
        raise ValueError("Mismatched NWS report")
    values = {}
    for field, unit, key, lo, hi, scale in [
        ("temperature", "degC", "temperature_c", -70, 65, 1),
        ("windSpeed", "km_h-1", "wind_speed_ms", 0, 325, 1 / 3.6),
        ("windGust", "km_h-1", "wind_gust_ms", 0, 400, 1 / 3.6),
        ("windDirection", "degree_(angle)", "wind_direction_deg", 0, 360, 1),
        ("relativeHumidity", "percent", "humidity_pct", 0, 100, 1),
        ("elevation", "m", "elevation_m", -300, 4600, 1),
    ]:
        sensor = report.get(field) or {}
        if sensor.get("unitCode") != "wmoUnit:" + unit:
            continue
        if field != "elevation" and sensor.get("qualityControl") not in ("V", "S", "C", "G"):
            continue
        value = sensor.get("value")
        if type(value) in (int, float) and lo <= value <= hi:
            values[key] = round(value * scale, 3)
    if not values.keys() - {"elevation_m"}:
        raise ValueError("No eligible RAWS readings")
    stamp = _instant(report["timestamp"])
    return dict(
        _row("raws", site, location["lat"], location["lon"], stamp, **values),
        name=location["name"],
        url=f"https://api.weather.gov/stations/{site}/observations/latest",
    )


@lru_cache(maxsize=512)
def _raws_site(site, bucket):
    if not re.fullmatch(r"[A-Z0-9]{3,8}", site):
        raise ValueError("Invalid station code")
    data = json.loads(_read(f"https://api.weather.gov/stations/{site}/observations/latest"))
    locations = _snapshot(config.data_dir / "field_observations/stations.json")
    return _raws_record(data, site, locations[site])


def _remote_weather(lat, lon, radius, bucket):
    stations = _snapshot(config.data_dir / "field_observations/stations.json")
    nearby = sorted((_km(lat, lon, p["lat"], p["lon"]), site) for site, p in stations.items())
    jobs = [_RAWS_POOL.submit(_raws_site, site, bucket) for km, site in nearby[:6] if km <= radius]
    done, pending = wait(jobs, timeout=5)
    for job in pending:
        job.cancel()
    rows = [job.result() for job in done if not job.exception()]
    if jobs and not rows:
        raise ValueError("NWS station reports unavailable")
    return rows


def _arc(source, lat, lon, radius, now):
    # Request exact point intersections for polygons. Nearby treatments are not necessarily
    # inside the requested cell and cannot stand in for a nonburnable barrier.
    point = source in ("scar", "treatment")
    fields, where, sort = {
        "nfmd": ("Site_Name,Sample,Fuel_Type,Sample_Average_Value,Modified_time", "Sample_Average_Value>0", "Sample"),
        "scar": ("FIRE_NAME,CONT_DATE,GIS_ACRES", "CONT_DATE IS NOT NULL", "CONT_DATE"),
        "treatment": (
            "PROJECT_NAME,TREATMENT_NAME,FILTERDATE_END,TREATED_ACRES,LAST_UPDATED",
            "TREATED_ACRES>0 AND FILTERDATE_END IS NOT NULL",
            "FILTERDATE_END",
        ),
    }[source]
    query = dict(
        f="json",
        where=where,
        outFields=fields,
        resultRecordCount=500,
        orderByFields=sort + " DESC",
        inSR=4326,
        outSR=4326,
        returnGeometry="false" if point else "true",
        geometryType="esriGeometryPoint" if point else "esriGeometryEnvelope",
        geometry=f"{lon},{lat}" if point else _box(lat, lon, radius),
        spatialRel="esriSpatialRelIntersects",
    )
    data = json.loads(_read(ARC[source] + "/query", **query))
    rows = []
    seen = set()
    for f in data["features"]:
        try:
            a = f["attributes"]
            y, x = (lat, lon) if point else (f["geometry"]["y"], f["geometry"]["x"])
            stamp = _epoch(a[sort])
            if stamp > now:
                continue
            if source == "nfmd":
                name = f"{a['Site_Name']} · {a['Fuel_Type']}"
                moisture = float(a["Sample_Average_Value"])
                if not (0 < moisture < 600) or name in seen or _epoch(a["Modified_time"]) > now:
                    continue
                seen.add(name)
                rows.append(
                    dict(
                        _row(source, name, y, x, stamp, fuel_moisture_pct=moisture),
                        available_at=_epoch(a["Modified_time"]).isoformat(),
                    )
                )
            elif source == "scar":
                rows.append(_row(source, a["FIRE_NAME"], y, x, stamp, burned_acres=float(a["GIS_ACRES"])))
            elif source == "treatment" and _epoch(a["LAST_UPDATED"]) <= now:
                name = f"{a['PROJECT_NAME']} · {a['TREATMENT_NAME']}"
                rows.append(
                    dict(
                        _row(source, name, y, x, stamp, treated_acres=float(a["TREATED_ACRES"])),
                        available_at=_epoch(a["LAST_UPDATED"]).isoformat(),
                    )
                )
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
    return rows


def _stream(lat, lon, radius):
    data = json.loads(_read(USGS, parameter_code="00060", bbox=_box(lat, lon, radius), limit=500, f="json"))
    rows = []
    for f in data["features"]:
        try:
            a = f["properties"]
            x, y = f["geometry"]["coordinates"][:2]
            if (
                a["parameter_code"] == "00060"
                and a["unit_of_measure"] == "ft^3/s"
                and 0 <= float(a["value"]) <= 10_000_000
            ):
                rows.append(
                    dict(
                        _row(
                            "usgs",
                            a["monitoring_location_id"],
                            y,
                            x,
                            _instant(a["time"]),
                            streamflow_cms=round(float(a["value"]) * 0.028316846592, 4),
                        ),
                        available_at=_instant(a["last_modified"]).isoformat(),
                    )
                )
        except (TypeError, KeyError, ValueError):
            continue
    return rows


def _snow(lat, lon, radius, now):
    sites = json.loads((config.data_dir / "environment/cdec.json").read_text())
    ids = [s for s, coords in sites.items() if _km(lat, lon, *coords) <= radius]
    if not ids:
        return []
    day = now.astimezone(PST).date()
    raw = _read(
        CDEC, Stations=",".join(ids), SensorNums=3, dur_code="D", Start=str(day - timedelta(days=3)), End=str(day)
    )
    rows = {}
    for a in csv.DictReader(io.StringIO(raw.decode())):
        try:
            site = a["STATION_ID"]
            if (
                site not in ids
                or a["UNITS"] != "INCHES"
                or a["SENSOR_NUMBER"] != "3"
                or not 0 <= float(a["VALUE"]) < 300
            ):
                continue
            stamp = datetime.strptime(a["OBS DATE"], "%Y%m%d %H%M").replace(tzinfo=PST)
            if stamp <= now and (site not in rows or stamp > _instant(rows[site]["observed_at"])):
                rows[site] = _row(
                    "cdec", site, *sites[site], stamp, snow_water_equivalent_mm=round(float(a["VALUE"]) * 25.4, 2)
                )
        except (KeyError, ValueError, TypeError):
            continue
    return list(rows.values())


def firms(raw):
    rows = []
    for a in csv.DictReader(io.StringIO(raw.decode())):
        try:
            if a["confidence"].lower() not in {"n", "h", "nominal", "high"} or a.get("type", "0") != "0":
                continue
            y, x = float(a["latitude"]), float(a["longitude"])
            if 31 <= y <= 44 and -128 <= x <= -111 and 0 <= float(a["frp"]) <= 1e6:
                stamp = datetime.strptime(a["acq_date"] + a["acq_time"].zfill(4), "%Y-%m-%d%H%M").replace(tzinfo=UTC)
                rows.append(_row("firms", a["satellite"] + " VIIRS", y, x, stamp, frp_mw=float(a["frp"])))
        except (KeyError, ValueError, TypeError):
            continue
    return rows


def satellite(source, raw):
    """One complete ABI fire scene or GLM 20-second granule, in native NOAA units."""
    import h5py
    import numpy as np
    from rasterio.warp import transform

    def attr(obj, key, default=0.0):
        return float(np.asarray(obj.attrs.get(key, default)).item())

    def scaled(ds):
        values = ds[:]
        missing = values == attr(ds, "_FillValue", -999999)
        if ds.attrs.get("_Unsigned") == b"true" and values.dtype.kind == "i":
            values = values.view(f"u{values.itemsize}")
        return np.where(missing, np.nan, values.astype(float) * attr(ds, "scale_factor", 1) + attr(ds, "add_offset"))

    with h5py.File(io.BytesIO(raw), "r") as f:
        end = _instant(f.attrs["time_coverage_end"].decode())
        if source == "glm":
            if f["flash_lat"].size > 500_000:
                raise ValueError("Unexpected GLM granule dimensions")
            y, x = f["flash_lat"][:], f["flash_lon"][:]
            power = scaled(f["flash_energy"])
            keep = (f["flash_quality_flag"][:] == 0) & (y >= 31) & (y <= 44) & (x >= -128) & (x <= -111)
            # Report granule end for all flashes. These optical flashes are not confirmed ground strikes.
            return [
                _row("glm", "G18 GLM", y[i], x[i], end, flash_energy_j=float(power[i]))
                for i in np.nonzero(keep)[0]
                if 0 <= power[i] < 1
            ]
        if f["Mask"].shape != (1500, 2500) or f["Power"].shape != (1500, 2500):
            raise ValueError("Expected a GOES CONUS fire scene")
        mask = f["Mask"][:]
        r, c = np.nonzero(np.isin(mask, [10, 11, 13, 30, 31, 33]))
        if not len(r):
            return []
        proj = f["goes_imager_projection"]
        height = attr(proj, "perspective_point_height")
        crs = (
            "+proj=geos +sweep=x +units=m +lon_0="
            + str(attr(proj, "longitude_of_projection_origin"))
            + f" +h={height} +a={attr(proj, 'semi_major_axis')} +b={attr(proj, 'semi_minor_axis')}"
        )
        x, y = transform(crs, "EPSG:4326", scaled(f["x"])[c] * height, scaled(f["y"])[r] * height)
        mw = f["Power"][:][r, c]
        rows = []
        for i, (xx, yy) in enumerate(zip(x, y)):
            if 31 <= yy <= 44 and -128 <= xx <= -111:
                values = {"fire_mask": int(mask[r[i], c[i]])}
                if 0 <= mw[i] <= 200000:
                    values["frp_mw"] = round(float(mw[i]), 3)
                rows.append(_row("goes", "G18 ABI", yy, xx, end, **values))
        return rows


def _satellite_key(source, now):
    product = "GLM-L2-LCFA" if source == "glm" else "ABI-L2-FDCC"
    for hour in (now, now - timedelta(hours=1)):
        prefix = hour.strftime(product + "/%Y/%j/%H/")
        listing = ElementTree.fromstring(_read(S3, **{"list-type": "2", "prefix": prefix, "max-keys": 250}))
        keys = []
        for item in listing.findall(".//{*}Key"):
            key = item.text or ""
            if not key.startswith(prefix) or not re.fullmatch(r"[A-Z0-9/_-]+_s\d{14}_e\d{14}_c\d{14}\.nc", key):
                continue
            created = datetime.strptime(key[-17:-3], "%Y%j%H%M%S%f").replace(tzinfo=UTC)
            if now - timedelta(minutes=30) <= created <= now:
                keys.append(key)
        if keys:
            return max(keys)
    raise ValueError("No recent NOAA granule")


@lru_cache(maxsize=12)
def _regional(source, minute):
    if source == "firms":
        return firms(_read(FIRMS))
    now = datetime.fromtimestamp(minute * 60, tz=UTC)
    return satellite(source, _read(S3 + _satellite_key(source, now)))


@lru_cache(maxsize=100)
def fetch(source, lat, lon, radius, minute):
    now = datetime.fromtimestamp(minute * 60, tz=UTC)
    if source == "raws":
        return _remote_weather(lat, lon, radius, minute // 5)
    if source in ARC:
        return _arc(source, lat, lon, radius, now)
    if source == "usgs":
        return _stream(lat, lon, radius)
    if source == "cdec":
        return _snow(lat, lon, radius, now)
    return _regional(source, minute)


def _inside(ring, lat, lon):
    # Ray crossing for the small, simplified local FRAP polygons.
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _burns(lat, lon):
    rows = []
    for feature in json.loads((config.data_dir / "fire_perimeters.json").read_text())["features"]:
        g = feature["geometry"]
        polygons = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for outer, *holes in polygons:
            if _inside(outer, lat, lon) and not any(_inside(h, lat, lon) for h in holes):
                p = feature["properties"]
                date = datetime.fromisoformat(p["containment_date"]).replace(tzinfo=PST) + timedelta(days=1)
                rows.append(_row("scar", p["name"], lat, lon, date, burned_acres=p["reported_acres"]))
                break
    return rows


@lru_cache(maxsize=2)
def _snapshot(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _select(source, rows, lat, lon, radius, cutoff, require_fresh):
    found = []
    for p in rows:
        try:
            if p["source"] != source or not p["values"] or not all(math.isfinite(v) for v in p["values"].values()):
                continue
            observed = _instant(p["observed_at"])
            age = (cutoff - observed).total_seconds() / 3600
            if age < 0 or not (31 <= p["latitude"] <= 44 and -128 <= p["longitude"] <= -111):
                continue
            if p.get("available_at") and _instant(p["available_at"]) > cutoff:
                continue
            distance = _km(lat, lon, p["latitude"], p["longitude"])
            current = age <= SOURCES[source][2]
            if distance > radius or (require_fresh and not current):
                continue
            if source in ("scar", "treatment") and distance > 0.0001:
                continue
            found.append(dict(p, distance_km=round(distance, 2), age_hours=round(age, 3), fresh=current))
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    found.sort(key=lambda r: (not r["fresh"], r["distance_km"], r["age_hours"]))
    return found


def nearby(latitude, longitude, radius_km=50, live=False, as_of=None):
    now = datetime.now(UTC)
    cutoff = as_of or now
    if cutoff.tzinfo is None or cutoff > now or (live and as_of):
        raise ValueError("Use a past timestamp with offset in archive mode only")
    cutoff = cutoff.astimezone(UTC)
    errors = {}
    if live:
        jobs = {_POOL.submit(fetch, k, latitude, longitude, radius_km, int(now.timestamp() // 60)): k for k in SOURCES}
        done, pending = wait(jobs, timeout=min(config.live_data_timeout_seconds, 7))
        groups = {}
        for future in pending:
            future.cancel()
            errors[jobs[future]] = "Upstream request timed out"
        for future in done:
            try:
                groups[jobs[future]] = future.result()
            except (
                ImportError,
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
                OSError,
                RuntimeError,
                ElementTree.ParseError,
                OverflowError,
                IndexError,
                AttributeError,
                csv.Error,
            ):
                errors[jobs[future]] = "Feed unreachable or invalid response"
    else:
        try:
            snapshot = _snapshot(config.data_dir / "environment/snapshot.json")
            groups = {k: snapshot.get(k, []) for k in SOURCES}
        except (OSError, ValueError):
            groups = {}
            errors = {k: "Archive unavailable" for k in SOURCES}
    try:
        scars = _burns(latitude, longitude)
        if scars:
            groups["scar"] = groups.get("scar", []) + scars
    except (OSError, KeyError, ValueError):
        pass
    output = []
    sources = []
    environment = {}
    for key, (name, url, hours) in SOURCES.items():
        found = _select(key, groups.get(key, []), latitude, longitude, radius_km, cutoff, live)
        limit = 64 if key in ("firms", "goes", "glm") else 8
        selected = found[:limit]
        status = "available" if selected else "unavailable" if key in errors else "empty"
        detail = "Current observations" if live else "Archive sample"
        if not selected:
            detail = errors.get(key, "No current observations nearby" if live else "No nearby archive match")
        elif key in ("glm", "goes"):
            detail = "Single NOAA satellite scan" if live else "Archived satellite observations"
        elif key in ("scar", "treatment"):
            detail = "Point intersects mapped area"
        if key == "glm":
            detail += ". Optical flashes do not identify ground strikes."
        if key == "nfmd":
            detail += ". Samples can be delayed. Keep live and dead fuel moisture distinct."
        if key in errors and selected:
            detail = "Local perimeter only. Live feed unavailable."
        sources.append(
            dict(
                id=key,
                name=name,
                url=url,
                status=status,
                detail=detail,
                count=len(selected),
                matching=len(found),
                max_age_hours=hours,
            )
        )
        output.extend(selected)
        # Keep retrospective examples out of present-day models. Never infer lightning
        # probability from flash counts, or dead fuel moisture from a live fuel sample.
        if selected and selected[0]["fresh"] and (live or as_of):
            if key in ("usgs", "cdec"):
                environment.update(selected[0]["values"])
            if key == "scar":
                environment["burn_age_months"] = round(selected[0]["age_hours"] / (24 * 30.4375), 2)
    return dict(
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        as_of=cutoff.isoformat(),
        mode="live" if live else "archive",
        sources=sources,
        observations=output,
        environment=environment,
    )
