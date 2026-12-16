"""One local snapshot of a public WFIGS daily perimeter query.

The product retains past shapes. Its edit clock is not an availability clock.
The history below describes this client's selected input, not upstream validity.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx

from src.data_ingestion.receipts import Edition, digest, encode, fetch_bytes

SOURCE = "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Daily_Perimeters_Public/FeatureServer/0/query"
LIMIT = 16 * 1024 * 1024
MAX_FEATURES = 500
UTC = timezone.utc
PUBLIC = {
    "poly_FeatureAccess": "Public",
    "poly_FeatureCategory": "Wildfire Daily Fire Perimeter",
    "poly_FeatureStatus": "Approved",
    "poly_IsVisible": "Yes",
    "poly_DeleteThis": "No",
}
FIELDS = (
    "OBJECTID",
    "poly_IRWINID",
    "poly_SourceGlobalID",
    "poly_SourceOID",
    "poly_PolygonDateTime",
    "poly_DateCurrent",
    "poly_Source",
    *PUBLIC,
)


def _id(text):
    if not isinstance(text, str):
        raise ValueError("Expected one IRWIN UUID")
    uid = UUID(text)
    if uid.int == 0:
        raise ValueError("An empty IRWIN identifier cannot identify an incident")
    return str(uid).upper()


def query(incident):
    uid = _id(incident)
    # The service uses both braced and unbraced incident IDs. Never interpolate
    # user input into the expression without parsing and canonicalizing it.
    where = [f"UPPER(poly_IRWINID) IN ('{uid}','{{{uid}}}')", "poly_Source LIKE '% NIFS'"]
    where.extend(f"{k}='{v}'" for k, v in PUBLIC.items())
    return dict(
        where=" AND ".join(where),
        outFields=",".join(FIELDS),
        outSR=4326,
        f="geojson",
        orderByFields="OBJECTID ASC",
        resultRecordCount=MAX_FEATURES + 1,
    )


def _now():
    return datetime.now(UTC)


def capture(client: httpx.Client, incident: str) -> dict:
    uid = _id(incident)
    params = query(uid)
    start = _now()
    raw = fetch_bytes(client, SOURCE, params, LIMIT)
    end = _now()
    data = dict(
        source=SOURCE,
        incident=uid,
        params=params,
        requested=start.isoformat(),
        received=end.isoformat(),
        response=raw.decode("utf-8"),
        response_sha256=digest(raw),
    )
    receipt = dict(data, receipt_sha256=digest(encode(data)))
    snapshot(receipt)
    return receipt


def _stamp(ms):
    # Older exports can have missing dates or typos in the calendar year.
    if type(ms) is not int or not 0 < ms < 253402300800000:
        return None
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)


def _polygon(geometry):
    """Check GeoJSON structure and coordinate ranges, without changing the geometry."""
    if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("Expected a polygonal GeoJSON geometry")
    parts = geometry.get("coordinates")
    if geometry["type"] == "Polygon":
        parts = [parts]
    if not isinstance(parts, list) or not parts:
        raise ValueError("Empty or malformed perimeter")
    for part in parts:
        if not isinstance(part, list) or not part:
            raise ValueError("Missing perimeter rings")
        for ring in part:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Expected a closed perimeter ring")
            for p in ring:
                if (
                    not isinstance(p, list)
                    or len(p) != 2
                    or any(type(q) not in (int, float) for q in p)
                    or not -180 <= p[0] <= 180
                    or not -90 <= p[1] <= 90
                ):
                    raise ValueError("Invalid longitude/latitude pair")


@dataclass(frozen=True)
class Snapshot:
    stream: str
    received: datetime
    total: int
    eligible: int
    payload: bytes | None


def snapshot(receipt: dict) -> Snapshot:
    """Verify receipt integrity. Only rank records in this one local response."""
    if not isinstance(receipt, dict) or not isinstance(receipt.get("response"), str):
        raise ValueError("Expected a perimeter receipt")
    data = receipt.copy()
    uid = _id(data["incident"])
    check = data.pop("receipt_sha256")
    raw = data["response"].encode()
    if (
        data["source"] != SOURCE
        or data["params"] != query(uid)
        or len(raw) > LIMIT
        or digest(raw) != data["response_sha256"]
        or digest(encode(data)) != check
    ):
        raise ValueError("Invalid perimeter receipt source, query, size or checksum")
    start, end = (datetime.fromisoformat(data[k]) for k in ("requested", "received"))
    if start.utcoffset() != timedelta() or end.utcoffset() != timedelta() or start > end:
        raise ValueError("Expected ordered UTC receipt times")
    doc = json.loads(raw)
    if (
        not isinstance(doc, dict)
        or doc.get("type") != "FeatureCollection"
        or "error" in doc
        or doc.get("exceededTransferLimit")
        or (isinstance(doc.get("properties"), dict) and doc["properties"].get("exceededTransferLimit"))
        or not isinstance(doc.get("features"), list)
        or len(doc["features"]) > MAX_FEATURES
    ):
        raise ValueError("Invalid, incomplete or oversized perimeter collection")
    if "crs" in doc:
        crs = doc["crs"]["properties"]["name"]
        if crs not in ("urn:ogc:def:crs:OGC:1.3:CRS84", "urn:ogc:def:crs:EPSG::4326", "EPSG:4326"):
            raise ValueError("Unexpected coordinate reference system")
    stream = "WFIGS." + uid
    seen = set()
    options = []
    for f in doc["features"]:
        if not isinstance(f, dict) or f.get("type") != "Feature" or not isinstance(f.get("properties"), dict):
            raise ValueError("Malformed perimeter feature")
        p = f["properties"]
        if (
            set(p) != set(FIELDS)
            or any(p[k] != v for k, v in PUBLIC.items())
            or _id(p["poly_IRWINID"]) != uid
            or not isinstance(p["poly_Source"], str)
            or not re.fullmatch(r"[0-9]{4} NIFS", p["poly_Source"])
        ):
            raise ValueError("Unexpected fields, access, source or incident")
        oid = p["OBJECTID"]
        if type(oid) is not int or oid < 0 or oid in seen or f.get("id", oid) != oid:
            raise ValueError("Invalid or duplicate object identifier")
        seen.add(oid)
        _polygon(f["geometry"])
        observed, edited = _stamp(p["poly_PolygonDateTime"]), _stamp(p["poly_DateCurrent"])
        if (
            observed is None
            or edited is None
            or not observed <= edited <= end
            or observed.year != int(p["poly_Source"][:4])
            or observed.time() == datetime.min.time()
        ):
            continue
        options.append((observed, edited, oid, f))
    payload = None
    if options:
        observed, _, oid, f = max(options)
        payload = encode(
            dict(
                type="Feature",
                id=oid,
                geometry=f["geometry"],
                properties=f["properties"],
                stream=stream,
                observed=observed.isoformat(),
            )
        )
    return Snapshot(stream, end, len(seen), len(options), payload)


def history(receipts):
    """The selected input persists until a complete response changes it or clears it."""
    batches = sorted((snapshot(r) for r in receipts), key=lambda s: (s.stream, s.received))
    versions = {}
    pending = {}
    previous = {}
    for row in batches:
        stream = row.stream
        if previous.get(stream) == row.received:
            raise ValueError("Duplicate local receipt time for incident")
        previous[stream] = row.received
        current = pending.get(stream)
        if current is not None:
            if row.payload == current.payload:
                continue
            current.expires = row.received
            del pending[stream]
        if row.payload is not None:
            edition = Edition(row.received, row.payload)
            if (stream, edition.key) in versions:
                raise ValueError("Duplicate edition key")
            pending[stream] = edition
            versions[stream, edition.key] = edition
    return versions
