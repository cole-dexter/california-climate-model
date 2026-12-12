"""Refresh the offline landscape extracts. Run as a module from the project root (docs/landscape.md)."""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from shapely import make_valid, orient_polygons, set_precision
from shapely.geometry import MultiPolygon, mapping, shape

from src.climate.replays import HISTORICAL_EVENTS
from src.data_ingestion.landscape import _DEM, _LANDFIRE, _bbox, _bounds, _export
from src.utils.config import config

FIRE_SERVICE = (
    "https://services1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/"
    "California_Historic_Fire_Perimeters/FeatureServer/0/query"
)
EVT_TABLE = "https://landfire.gov/sites/default/files/CSV/LF2025/LF2025_EVT.csv"
FIRES = {
    "camp_fire_2018": (2018, "CAMP", "BTU"),
    "woolsey_fire_2018": (2018, "WOOLSEY", "LAC"),
    "august_complex_2020": (2020, "AUGUST COMPLEX", "MNF"),
}


def perimeter(event_id, year, name, unit):
    query = {
        "f": "geojson",
        "where": f"YEAR_={year} AND FIRE_NAME='{name}' AND UNIT_ID='{unit}'",
        "outFields": "YEAR_,FIRE_NAME,UNIT_ID,INC_NUM,ALARM_DATE,CONT_DATE,GIS_ACRES,COMPLEX_NAME",
        "outSR": 4326,
        "returnGeometry": "true",
        "geometryPrecision": 7,
    }
    response = httpx.get(FIRE_SERVICE, params=query, timeout=60)
    response.raise_for_status()
    (record,) = response.json()["features"]
    fields = record["properties"]
    # Repair nested shells before simplifying. ArcGIS server-side generalization can drop holes.
    boundary = make_valid(shape(record["geometry"]))
    if boundary.geom_type == "GeometryCollection":
        polygons = []
        for part in boundary.geoms:
            if part.geom_type == "Polygon":
                polygons.append(part)
            elif part.geom_type == "MultiPolygon":
                polygons.extend(part.geoms)
        boundary = MultiPolygon(polygons)
    reduced = orient_polygons(set_precision(boundary.simplify(0.00065, preserve_topology=True), 0.00001))
    if not reduced.is_valid or abs(reduced.area / boundary.area - 1) > 0.01:
        raise ValueError(f"Review changed perimeter for {name}")
    record["geometry"] = mapping(reduced)
    record["properties"] = {
        "event_id": event_id,
        "name": name,
        "unit_id": unit,
        "incident_number": fields["INC_NUM"],
        "reported_acres": fields["GIS_ACRES"],
        "containment_date": datetime.fromtimestamp(fields["CONT_DATE"] / 1000, timezone.utc).date().isoformat(),
        "stage": "final",
        "source": "CAL FIRE / FRAP · California Historical Fire Perimeters (generalized, CC BY)",
        "source_url": "https://data.ca.gov/dataset/california-historical-fire-perimeters",
    }
    return json.dumps(record, separators=(",", ":"), ensure_ascii=False)


def grids():
    locations = [(34.1408, -118.8062, 2025)]
    for key in FIRES:
        event = HISTORICAL_EVENTS[key]
        locations.append((event["latitude"], event["longitude"], 2016))
    bands = {}
    for lat, lon, year in locations:
        for cell_size_m, n in [(120, 65), (150, 57)]:
            bounds = _bounds(lat, lon, cell_size_m, n)
            for product in ["DEM", "FBFM40", "EVT"] if year == 2025 else ["DEM", "FBFM40"]:
                dem = product == "DEM"
                url = _DEM if dem else _LANDFIRE.format(year=year, product=product)
                values = _export(url, bounds, n, dem)
                if not np.isfinite(values).all() or (dem and (values.min() < -150 or values.max() > 5000)):
                    raise ValueError(f"Incomplete {product} for {lat}, {lon}")
                bands[f"{product}_{year}_{n}_{_bbox(bounds)}"] = values.astype("float32" if dem else "int16")
    return bands


def build(output: Path):
    config.live_data_timeout_seconds = 60
    records = [perimeter(key, *spec) for key, spec in FIRES.items()]
    response = httpx.get(EVT_TABLE, timeout=60, follow_redirects=True)
    response.raise_for_status()
    rows = csv.DictReader(response.content.decode("utf-8-sig").splitlines())
    labels = {row["VALUE"]: row["EVT_NAME"] for row in rows if int(row["VALUE"]) > 0}
    bands = grids()
    (output / "fire_perimeters.json").write_text(
        '{"type":"FeatureCollection","features":[\n' + ",\n".join(records) + "\n]}\n", encoding="utf-8"
    )
    (output / "landfire_evt_2025.json").write_text(
        json.dumps(labels, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    np.savez_compressed(output / "landscape_samples.npz", **bands)


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1] / "data")
