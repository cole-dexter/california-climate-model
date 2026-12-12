"""Capture GeoMAC, NIST, IEM and landscape inputs for two 2018 grid replays.

Run python -m scripts.archive_progression with openpyxl and Shapely >=2.1.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import time
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
import openpyxl
import shapely
from shapely.geometry import mapping, shape

from scripts.archive_weather import DATA, HOUR, UTC, PACIFIC, station_row
from scripts.archive_resolution_study import SOURCES
from src.data_ingestion.landscape import _bounds, _export
from src.utils.config import config

GEOMAC = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/Historic_Geomac_Perimeters_2018/FeatureServer/0"
)
METADATA = (
    "https://www.arcgis.com/sharing/rest/content/items/e51384680f7e47bf9a93c8b61e83bdfc/info/metadata/metadata.xml"
)
NIST = "https://data.nist.gov/od/ds/mds2-2954/NIST%20TN%202135%20Appendix%20F%20Fire%20Spread%20Data.xlsx"
NIST_SHA256 = "14fac49ca633d4c944fcb2ba2b22e95ea8751b8d0dd58216a836d2b6e89268a3"
EVENTS = {
    "camp_fire_2018": ("2018-CABTU-016737", [1052, 1053, 5761]),
    "woolsey_fire_2018": ("2018-CAVNC-091023", [1305, 1281, 5760]),
}
N, CELL = 121, 600


def fetch(url):
    for wait in (1, 3, 8):
        r = httpx.get(url, follow_redirects=True, timeout=60)
        if r.status_code not in (429, 502, 503, 504):
            return r.raise_for_status().content
        time.sleep(wait)
    r.raise_for_status()


def photos(raw):
    if hashlib.sha256(raw).hexdigest() != NIST_SHA256:
        raise ValueError("Changed NIST workbook, review date convention and columns")
    items = []
    for ws in openpyxl.load_workbook(io.BytesIO(raw), read_only=True):
        for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
            if row[10] != "S" or row[11] or row[4] != 0 or row[3] != "Photo" or row[7] != "Photo":
                continue
            # Workbook stores 2021 on month/day cells. NIST specifies the 2018 event.
            day = row[1]
            if day.year != 2021 or day.month != 11 or day.day not in (8, 9):
                raise ValueError("Unexpected NIST date")
            stamp = datetime.combine(day.date().replace(year=2018), row[2], tzinfo=PACIFIC)
            items.append(dict(sheet=ws.title, row=i, observed_at=stamp.isoformat(), latitude=row[5], longitude=row[6]))
    return sorted(items, key=lambda p: p["observed_at"])


def polygon(incident, oid):
    url = f"{GEOMAC}/query?f=geojson&objectIds={oid}&outFields=%2A&outSR=4326&geometryPrecision=6"
    (feature,) = json.loads(fetch(url))["features"]
    fields = feature["properties"]
    if fields["uniquefireidentifier"] != incident or fields["OBJECTID"] != oid:
        raise ValueError("GeoMAC incident or object ID changed")
    # Metadata explicitly defines local wall time despite Esri's epoch encoding.
    local = datetime.fromtimestamp(fields["perimeterdatetime"] / 1000, UTC).replace(tzinfo=PACIFIC)
    source = shape(feature["geometry"])
    fixed = shapely.make_valid(source)
    display = shapely.orient_polygons(fixed.simplify(0.0001))
    if display.geom_type not in ("Polygon", "MultiPolygon") or not display.is_valid:
        raise ValueError("Invalid map geometry")
    props = dict(
        observed_at=local.isoformat(),
        method=fields["mapmethod"],
        object_id=oid,
        source_url=url,
        observed_acres=round(fields["gisacres"], 2),
        repaired=not source.is_valid,
    )
    return dict(type="Feature", properties=props, geometry=mapping(display))


def weather(meta, start, hours):
    url = httpx.URL(meta["url"]).copy_set_param("station", meta["station"])
    url = url.copy_set_param("sts", (start - 2 * HOUR).strftime("%Y-%m-%dT%H:00Z"))
    url = url.copy_set_param("ets", (start + 38 * HOUR).strftime("%Y-%m-%dT%H:00Z"))
    samples = {}
    for row in csv.DictReader(fetch(url).decode().splitlines()):
        stamp = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        if row["station"] == meta["station"]:
            samples[stamp] = station_row(row, stamp)
    rows = []
    for hr in range(hours):
        tick = start + hr * HOUR
        stamp = max(t for t in samples if tick - HOUR < t <= tick)
        rows.append(samples[stamp])
    return str(url), rows


def terrain(key, product, bounds):
    band = _export(SOURCES[product], bounds, N, product == "DEM")
    if not np.isfinite(band).all():
        raise ValueError(f"Invalid {product} grid for {key}")
    return band.astype("<f4" if product == "DEM" else "<i2")


def build(directory: Path):
    db = json.loads((DATA / "historical_weather/observed.json").read_text())["cases"]
    records = json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]
    manifest = dict(
        source=GEOMAC,
        metadata_url=METADATA,
        terrain_sources=SOURCES,
        nist_source=NIST,
        nist_sha256=NIST_SHA256,
        cell_size_m=CELL,
        grid_dimension=N,
        retrieved_utc=datetime.now(UTC).date().isoformat(),
        events={},
    )
    config.live_data_timeout_seconds = 100
    files = {}
    bands = {}
    for key, (incident, oids) in EVENTS.items():
        bm = next(r for r in records if r["id"] == key)
        meta = db[key]["metadata"]
        start = datetime.fromisoformat(meta["start_time"]).astimezone(UTC)
        features = [polygon(incident, i) for i in oids]
        hours = math.ceil((datetime.fromisoformat(features[-1]["properties"]["observed_at"]) - start) / HOUR)
        station_url, rows = weather(meta, start, hours)
        data = dict(type="FeatureCollection", features=features)
        files[key + ".geojson"] = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
        info = dict(
            name=bm["name"],
            start=meta["start_time"],
            start_url=meta["timing_url"],
            incident=incident,
            latitude=bm["latitude"],
            longitude=bm["longitude"],
            station_id=meta["station"],
            station_distance_km=meta["distance_km"],
            station_url=station_url,
            weather=rows,
        )
        if key == "camp_fire_2018":
            info["photos"] = photos(fetch(NIST))
        bounds = _bounds(info["latitude"], info["longitude"], CELL, N)
        for product in SOURCES:
            bands[key + "_" + product] = terrain(key, product, bounds)
        manifest["events"][key] = info
    archive = io.BytesIO()
    np.savez_compressed(archive, **bands)
    files["landscape.npz"] = archive.getvalue()
    manifest["sha256"] = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    directory.mkdir(exist_ok=True)
    for name, raw in files.items():
        (directory / name).write_bytes(raw)
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build(DATA / "progression")
