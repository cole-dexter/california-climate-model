"""Independent, point-based context for interpreting hazard screens.

Fixed upstream products and two optional operator-supplied science files. No
client-supplied URLs, credentials, filenames, raster expressions or SQL.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore

import httpx
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import Window

from .environment import UTC, _epoch, _instant, _km, _read, _stream, USGS

MRMS = "https://mrms.ncep.noaa.gov/2D/MultiSensor_QPE_01H_Pass2/MRMS_MultiSensor_QPE_01H_Pass2.latest.grib2.gz"
WBD = "https://hydro.nationalmap.gov/arcgis/rest/services/wbd/MapServer/6"
BASIN = "https://services.arcgis.com/v01gqwM5QqNysAAi/arcgis/rest/services/USGS_Post_Fire_Hazard_Assessment_Data/FeatureServer/4"
GEFS = "https://ensemble-api.open-meteo.com/v1/ensemble"
AIRNOW = "https://files.airnowtech.org/airnow"
HRRR = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com"
SMAP = "https://nsidc.org/data/spl4smgp"
MTBS = "https://burnseverity.cr.usgs.gov/direct-download"
HOUR = timedelta(hours=1)
_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="hazard-context")
_SLOTS = BoundedSemaphore(2)


class _NoSample(ValueError):
    """Only fixed, non-sensitive explanations are exposed in the API."""


def _value(label, value, unit=""):
    return {"label": label, "value": value, "unit": unit}


def _result(valid, detail, *values, **extra):
    return {
        "status": "available",
        "valid_at": valid.isoformat() if valid else None,
        "detail": detail,
        "readings": list(values),
        **extra,
    }


def _grib(raw, lat, lon, field, unit):
    # A single binary GRIB message, never a GDAL virtual filename.
    if not raw.startswith(b"GRIB") or not raw.endswith(b"7777"):
        raise ValueError("Bad GRIB")
    with rasterio.io.MemoryFile(raw) as memory, memory.open(driver="GRIB") as ds:
        tags = ds.tags(1)
        if (
            ds.count != 1
            or ds.width * ds.height > 25_000_000
            or tags["GRIB_ELEMENT"] != field
            or tags["GRIB_UNIT"] != unit
            or (field == "MASSDEN" and tags["GRIB_SHORT_NAME"] != "8-HTGL")
        ):
            raise ValueError("Unexpected GRIB field")
        x, y = transform("EPSG:4326", ds.crs, [lon], [lat])
        row, col = ds.index(x[0], y[0])
        if not (0 <= row < ds.height and 0 <= col < ds.width):
            raise _NoSample("Point outside the published grid.")
        sample = ds.read(1, window=Window(col, row, 1, 1), masked=True)[0, 0]
        if np.ma.is_masked(sample) or not math.isfinite(sample) or sample < 0:
            raise _NoSample("No valid pixel at this location.")
        return (
            float(sample),
            datetime.fromtimestamp(int(tags["GRIB_VALID_TIME"]), UTC),
            datetime.fromtimestamp(int(tags["GRIB_REF_TIME"]), UTC),
        )


@lru_cache(maxsize=2)
def _qpe_file(bucket):
    with gzip.GzipFile(fileobj=io.BytesIO(_read(MRMS))) as gz:
        data = gz.read(24_000_001)
    if len(data) > 24_000_000:
        raise ValueError("Oversized GRIB")
    return data


def _mrms(lat, lon, now):
    depth, valid, _ = _grib(_qpe_file(int(now.timestamp()) // 600), lat, lon, "MultiSensor_QPE_01H_Pass2", "[mm]")
    if not (now - 6 * HOUR <= valid <= now and depth <= 500):
        raise _NoSample("Missing or stale one-hour estimate.")
    return _result(
        valid,
        "Multi-sensor Pass 2 estimate for the hour ending at the stated time. About 1 km resolution.",
        _value("Precipitation", round(depth, 2), "mm"),
        _value("≥12.7 mm in one hour", "Yes" if depth >= 12.7 else "No"),
        product_url=MRMS,
    )


@lru_cache(maxsize=2)
def _smoke_file(cycle):
    url = f"{HRRR}/hrrr.{cycle:%Y%m%d}/conus/hrrr.t{cycle:%H}z.wrfsfcf04.grib2"
    index = _read(url + ".idx").decode().splitlines()
    i = next(i for i, row in enumerate(index) if ":MASSDEN:8 m above ground:4 hour fcst:" in row)
    start, end = (int(row.split(":")[1]) for row in index[i : i + 2])
    if not 0 <= start < end <= 1_000_000_000 or end - start > 8_000_000:
        raise ValueError("Bad field extent")
    requested = f"{start}-{end - 1}"
    with httpx.stream(
        "GET", url, headers={"Range": f"bytes={requested}", "Accept-Encoding": "identity"}, timeout=4
    ) as r:
        if r.status_code != 206 or not r.headers.get("content-range", "").startswith("bytes " + requested + "/"):
            raise ValueError("Server did not return the requested field")
        data = bytearray()
        for chunk in r.iter_raw(65536):
            if len(data) + len(chunk) > end - start:
                raise ValueError("Bad field length")
            data.extend(chunk)
        if len(data) != end - start:
            raise ValueError("Truncated GRIB")
        return bytes(data), url


def _smoke(lat, lon, now):
    cycle = now.replace(minute=0, second=0, microsecond=0) - 3 * HOUR
    data, url = _smoke_file(cycle)
    mass, valid, ref = _grib(data, lat, lon, "MASSDEN", "[kg/(m^3)]")
    if ref != cycle or valid != cycle + 4 * HOUR or mass > 1e-4:
        raise ValueError("Unexpected HRRR cycle or value")
    return _result(
        valid,
        "HRRR +4 h at 8 m above ground. Smoke alone excludes other sources of particulate matter.",
        _value("Smoke", round(mass * 1e9, 2), "µg/m³"),
        cycle=cycle.isoformat(),
        product_url=url,
    )


@lru_cache(maxsize=3)
def _airnow_file(hour):
    url = f"{AIRNOW}/{hour:%Y}/{hour:%Y%m%d}/HourlyAQObs_{hour:%Y%m%d%H}.dat"
    return _read(url).decode("utf-8-sig", errors="replace"), url


def _airnow(lat, lon, now):
    hour = now.replace(minute=0, second=0, microsecond=0) - 2 * HOUR
    data, url = _airnow_file(hour)
    candidates = []
    for r in csv.DictReader(io.StringIO(data)):
        if r["PM25_Measured"] != "1" or r["PM25_Unit"] != "UG/M3" or r["Status"] != "Active":
            continue
        try:
            ts = datetime.strptime(r["ValidDate"] + " " + r["ValidTime"], "%m/%d/%Y %H:%M").replace(tzinfo=UTC)
            y, x, pm = float(r["Latitude"]), float(r["Longitude"]), float(r["PM25"])
            if ts != hour or not (0 <= pm <= 10000 and -90 <= y <= 90 and -180 <= x <= 180):
                continue
            distance = _km(lat, lon, y, x)
            if distance <= 50:
                candidates.append((distance, r["SiteName"][:90], r["AQSID"][:18], pm))
        except (TypeError, ValueError):
            continue
    if not candidates:
        raise _NoSample("No measured PM₂.₅ within 50 km in the target report.")
    distance, name, site, pm = min(candidates)
    return _result(
        hour,
        f"{name} · {site} · {distance:.1f} km away. Preliminary all-source PM₂.₅ for the hour beginning at the stated time.",
        _value("PM₂.₅", pm, "µg/m³"),
        product_url=url,
    )


def _point(layer, lat, lon, **params):
    body = json.loads(
        _read(
            layer + "/query",
            geometry=f"{lon},{lat}",
            geometryType="esriGeometryPoint",
            inSR=4326,
            spatialRel="esriSpatialRelIntersects",
            outFields="*",
            returnGeometry="false",
            f="json",
            **params,
        )
    )
    return [row["attributes"] for row in body["features"]]


def _watershed(lat, lon, now):
    rows = _point(WBD, lat, lon)
    if len(rows) != 1:
        raise _NoSample("No unique subwatershed at this point.")
    row = rows[0]
    code = str(row["huc12"])
    area = float(row["areasqkm"])
    if not re.fullmatch(r"\d{12}", code) or not 0 < area <= 1e6:
        raise ValueError("Invalid watershed attributes")
    return _result(
        None,
        "USGS and USDA boundary at the selected point. Catchment area alone cannot establish flood risk.",
        _value("Subwatershed", str(row["name"])[:90]),
        _value("HUC12", code),
        _value("Area", round(area, 2), "km²"),
    )


def _gauge(lat, lon, now):
    candidates = []
    for row in _stream(lat, lon, 50):
        ts = _instant(row["observed_at"])
        km = _km(lat, lon, row["latitude"], row["longitude"])
        if km <= 50 and now - 6 * HOUR <= ts <= now and _instant(row["available_at"]) <= now:
            candidates.append((km, row["site"], ts, row["values"]["streamflow_cms"]))
    if not candidates:
        raise _NoSample("No recent discharge gauge within 50 km.")
    km, site, ts, flow = min(candidates)
    return _result(
        ts,
        f"{site} · {km:.1f} km away. Nearest gauge may drain a different basin. No flood stage inferred.",
        _value("Discharge", flow, "m³/s"),
    )


def _postfire(lat, lon, now):
    rows = _point(BASIN, lat, lon, orderByFields="assessment_date DESC", resultRecordCount=1)
    if not rows:
        raise _NoSample("No matching USGS basin assessment. Coverage is selective.")
    row = rows[0]
    ts = _epoch(row["assessment_date"])
    if ts > now or not row.get("BCH_Legend") or not row.get("fire_id"):
        raise ValueError("Invalid basin assessment")
    return _result(
        ts,
        "USGS mapped debris-flow scenario at assessment time. Separate from current conditions and burn severity.",
        _value("Fire", str(row["fire_id"])[:80]),
        _value("Combined hazard", str(row["BCH_Legend"])[:40]),
    )


def _ensemble(lat, lon, now):
    body = json.loads(
        _read(
            GEFS,
            latitude=lat,
            longitude=lon,
            hourly="precipitation,wind_speed_10m",
            models="gfs_seamless",
            forecast_hours=25,
            wind_speed_unit="ms",
            timezone="GMT",
        )
    )
    y, x = float(body["latitude"]), float(body["longitude"])
    if body["utc_offset_seconds"] != 0 or not (-90 <= y <= 90 and -180 <= x <= 180 and _km(lat, lon, y, x) <= 60):
        raise ValueError("Unexpected GEFS grid")
    hourly, units = body["hourly"], body["hourly_units"]
    first = now.replace(minute=0, second=0, microsecond=0)
    expected = [(first + i * HOUR).strftime("%Y-%m-%dT%H:%M") for i in range(25)]
    if hourly["time"] != expected:
        raise _NoSample("Forecast window does not match the current UTC hour.")
    totals = []
    wet = windy = 0
    for i in range(31):
        suffix = f"_member{i:02d}" if i else ""
        r, w = "precipitation" + suffix, "wind_speed_10m" + suffix
        if (
            units.get(r) != "mm"
            or units.get(w) != "m/s"
            or len(hourly.get(r, [])) != 25
            or len(hourly.get(w, [])) != 25
        ):
            continue
        rain, wind = hourly[r][1:], hourly[w][1:]
        if any(v is None or not 0 <= v <= 500 for v in rain) or any(v is None or not 0 <= v <= 150 for v in wind):
            continue
        totals.append(sum(rain))
        wet += int(max(rain) >= 12.7)
        windy += int(max(wind) >= 9)
    n = len(totals)
    if n < 16:
        raise _NoSample("Fewer than 16 complete ensemble members.")
    low, middle, high = np.percentile(totals, [10, 50, 90])
    return _result(
        first + 24 * HOUR,
        f"{n}/31 members, 24 hours ending at the stated time. Member shares are uncalibrated. Run time unavailable.",
        _value("Median precipitation", round(float(middle), 1), "mm"),
        _value("10th–90th percentile", f"{low:.1f}–{high:.1f}", "mm"),
        _value("Any hour ≥12.7 mm", round(wet * 100 / n, 1), "%"),
        _value("Any wind ≥9 m/s", round(windy * 100 / n, 1), "%"),
        member_count=n,
        expected_members=31,
        start_at=first.isoformat(),
    )


def _local_file(name):
    directory = os.environ.get("CA_HAZARD_DATA_DIR")
    path = Path(directory) / name if directory else None
    if not path or not path.is_file():
        raise _NoSample("Optional local product has not been installed.")
    return path


def _smap(lat, lon, now):
    import h5py

    # SPL4SMGP geophysical product has rectilinear EASE-Grid 2.0 lat/lon
    # arrays. Read only the axes and one selected grid cell.
    # The SPL4SMGP spec defines this filename timestamp as the midpoint of
    # the UTC averaging interval, independent of the J2000 internal epoch.
    directory = os.environ.get("CA_HAZARD_DATA_DIR")
    paths = Path(directory).glob("SMAP_L4_SM_gph_*.h5") if directory else []
    files = []
    for path in paths:
        match = re.fullmatch(r"SMAP_L4_SM_gph_(\d{8}T\d{6})_[A-Za-z0-9]+_\d{3}\.h5", path.name)
        if match and path.is_file():
            valid = datetime.strptime(match[1], "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
            if valid + 1.5 * HOUR <= now and valid.hour % 3 == 1 and valid.minute == 30 and valid.second == 0:
                files.append((valid, path))
    if not files:
        raise _NoSample("No completed SPL4SMGP granule installed.")
    valid, path = max(files)
    with h5py.File(path, "r") as h5:
        y, x = h5["cell_lat"], h5["cell_lon"]
        if y.shape != x.shape or y.ndim != 2:
            raise ValueError("Invalid SMAP coordinates")
        i, j = int(np.argmin(abs(y[:, 0] - lat))), int(np.argmin(abs(x[0, :] - lon)))
        yy, xx = float(y[i, j]), float(x[i, j])
        if not (-90 <= yy <= 90 and -180 <= xx <= 180 and _km(lat, lon, yy, xx) <= 10):
            raise _NoSample("No matching SMAP grid cell.")
        readings = []
        for field, label in (("sm_surface", "Surface · 0–5 cm"), ("sm_rootzone", "Root zone · 0–100 cm")):
            layer = h5["Geophysical_Data/" + field]
            units = str(layer.attrs.get("units", "")).replace(" ", "")
            if layer.shape != y.shape or not any(s in units for s in ("m3/m3", "m^3/m^3", "m3m-3")):
                raise ValueError("Unexpected soil moisture units")
            val = float(layer[i, j])
            if not 0 <= val <= 0.9 or val == layer.attrs.get("_FillValue") or not math.isfinite(val):
                raise _NoSample("No valid SMAP moisture retrieval for this cell.")
            readings.append(_value(label, round(val, 4), "m³/m³"))
    return _result(
        valid,
        "Midpoint of a three-hour assimilated estimate on a 9 km grid. Verify the date of this local file.",
        *readings,
        granule=path.name,
    )


def _severity(lat, lon, now):
    path = _local_file("mtbs_dnbr6.tif")
    meta = json.loads(_local_file("mtbs.json").read_text())
    stamp = datetime.strptime(meta["postfire_date"], "%Y-%m-%d").replace(tzinfo=UTC)
    if stamp > now or not meta.get("event") or meta.get("product") != "MTBS_dNBR6":
        raise ValueError("Unexpected MTBS metadata")
    with rasterio.open(path, driver="GTiff") as raster:
        if (
            raster.count != 1
            or raster.dtypes[0] not in ("uint8", "int16", "uint16")
            or not raster.crs.is_projected
            or raster.crs.linear_units != "metre"
            or not all(29.5 <= size <= 30.5 for size in raster.res)
        ):
            raise ValueError("Expected a 30 m projected MTBS raster")
        x, y = transform("EPSG:4326", raster.crs, [lon], [lat])
        i, j = raster.index(x[0], y[0])
        if not (0 <= i < raster.height and 0 <= j < raster.width):
            raise _NoSample("Outside the installed burn severity raster.")
        area = raster.read(1, window=Window(j - 16, i - 16, 33, 33), boundless=True, masked=True, fill_value=0)
        classes = {1: "Unburned or low", 2: "Low", 3: "Moderate", 4: "High"}
        point = int(area.filled(0)[16, 16])
        if point not in classes:
            raise _NoSample("Unclassified, non-processing or no-data burn severity pixel.")
        pixels = area.compressed()
        n = int(np.isin(pixels, [1, 2, 3, 4]).sum())
        moderate = int(np.isin(pixels, [3, 4]).sum())
        return _result(
            stamp,
            f"{str(meta['event'])[:80]}. Postfire image date. Share uses {n}/1089 classified pixels in a 990 m square.",
            _value("30 m class", classes[point]),
            _value("Moderate or high", round(100 * moderate / n, 1), "%"),
        )


# Product provenance and type travel with every result, including failures.
_PROVIDERS = {
    "mrms": ("NOAA MRMS", "Estimate", "https://www.nssl.noaa.gov/projects/mrms/", _mrms),
    "watershed": ("USGS watershed", "Boundary", WBD, _watershed),
    "flow": ("USGS streamflow", "Observation", USGS, _gauge),
    "ensemble": ("NOAA GEFS · Open-Meteo", "Forecast", "https://open-meteo.com/en/docs/ensemble-api", _ensemble),
    "airnow": ("EPA AirNow", "Observation", AIRNOW + "/docs/HourlyAQObsFactSheet.pdf", _airnow),
    "smoke": ("NOAA HRRR-Smoke", "Forecast", "https://registry.opendata.aws/noaa-hrrr-pds/", _smoke),
    "postfire": ("USGS postfire basin", "Assessment", BASIN, _postfire),
    "severity": ("USGS / USFS MTBS", "Local file", MTBS, _severity),
    "smap": ("NASA SMAP L4", "Local file", SMAP, _smap),
}


def _response(key, task):
    title, kind, url, _ = _PROVIDERS[key]
    detail = "Provider timed out. Try again later."
    if task.done():
        try:
            return {"key": key, "title": title, "kind": kind, "url": url, **task.result()}
        except _NoSample as exc:
            detail = str(exc)
        except Exception:
            # Isolate network, format and native raster failures. Never expose paths or upstream errors.
            detail = "Product unavailable or failed quality checks."
    else:
        task.cancel()
    return {
        "key": key,
        "title": title,
        "kind": kind,
        "url": url,
        "status": "unavailable",
        "valid_at": None,
        "detail": detail,
        "readings": [],
    }


@lru_cache(maxsize=64)
def _load(lat, lon, bucket):
    now = datetime.now(UTC)
    tasks = {k: _POOL.submit(spec[-1], lat, lon, now) for k, spec in _PROVIDERS.items()}
    wait(tasks.values(), timeout=8)
    sources = [_response(k, t) for k, t in tasks.items()]
    present = sum(s["status"] == "available" for s in sources)
    return {
        "latitude": lat,
        "longitude": lon,
        "checked_at": now.isoformat(),
        "sources": sources,
        "available": present,
        "status": "available" if present == len(sources) else "partial" if present else "unavailable",
    }


def source_evidence(lat: float, lon: float) -> dict:
    """Fetch independent point evidence with a bounded fan-out and five-minute cache."""
    if not _SLOTS.acquire(blocking=False):
        raise TimeoutError("Hazard sources busy")
    try:
        return _load(round(lat, 5), round(lon, 5), int(datetime.now(UTC).timestamp()) // 300)
    finally:
        _SLOTS.release()
