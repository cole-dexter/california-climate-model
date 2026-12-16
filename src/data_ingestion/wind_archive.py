"""Read historical HRRR surface fields with verifiable publication cutoffs."""

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import numpy as np
from rasterio.io import MemoryFile
from scipy.ndimage import map_coordinates

BUCKETS = {
    "aws": "https://noaa-hrrr-bdp-pds.s3.amazonaws.com",
    "gcs": "https://storage.googleapis.com/high-resolution-rapid-refresh",
}


@dataclass(frozen=True)
class WindSnapshot:
    issued: datetime
    valid: datetime
    published: datetime
    source: str
    checksum: str
    east: np.ndarray
    north: np.ndarray


def wind_range(index: str, cycle: datetime, lead: int) -> tuple[int, int]:
    """Inclusive GRIB byte range for one consecutive wind pair."""
    rows = [line.split(":") for line in index.splitlines() if line.strip()]
    date = f"d={cycle:%Y%m%d%H}"
    expected = ["10 m above ground", f"{lead} hour fcst"]
    matches = [
        i
        for i, row in enumerate(rows)
        if row[2:6] == [date, "UGRD", *expected] and i + 2 < len(rows) and rows[i + 1][2:6] == [date, "VGRD", *expected]
    ]
    if len(matches) != 1:
        raise ValueError("No unique HRRR 10 m forecast pair")
    i = matches[0]
    a, b, c = (int(rows[j][1]) for j in range(i, i + 3))
    if not 0 <= a < b < c <= a + 16000000:
        raise ValueError("Invalid wind offsets")
    return a, c - 1


def _coordinates(lat, lon):
    # The operational CONUS HRRR grid uses a spherical, tangent Lambert projection.
    phi0 = math.radians(38.5)
    n = math.sin(phi0)
    theta = n * np.radians(lon + 97.5)
    rho0 = 6371229 * math.cos(phi0) / n
    rho = rho0 * (math.tan(math.pi / 4 + phi0 / 2) / np.tan(math.pi / 4 + np.radians(lat) / 2)) ** n
    return rho * np.sin(theta), rho0 - rho * np.cos(theta), theta


def _verify_grid_vectors(raw):
    """GRIB2 grid definition template 3.30, Table 3.3 flag 5. HRRR uses grid axes."""
    base = 0
    for _ in range(2):
        if raw[base : base + 4] != b"GRIB" or raw[base + 7 : base + 8] != b"\x02":
            raise ValueError("Expected GRIB2")
        end = base + int.from_bytes(raw[base + 8 : base + 16], "big")
        if end > len(raw) or raw[end - 4 : end] != b"7777":
            raise ValueError("Truncated GRIB2 message")
        pos = base + 16
        while pos + 5 <= end - 4:
            length = int.from_bytes(raw[pos : pos + 4], "big")
            if length < 5 or pos + length > end - 4:
                raise ValueError("Invalid GRIB2 section length")
            if raw[pos + 4] == 3:
                if length < 47 or int.from_bytes(raw[pos + 12 : pos + 14], "big") != 30 or not raw[pos + 46] & 8:
                    raise ValueError("Expected Lambert grid-relative wind")
                break
            pos += length
        else:
            raise ValueError("Missing grid definition")
        base = end
    if base != len(raw):
        raise ValueError("Unexpected content after wind pair")


def _points(latitude, longitude):
    lat, lon = np.asarray(latitude, float), np.asarray(longitude, float)
    if (
        lat.ndim != 1
        or lat.shape != lon.shape
        or not len(lat)
        or not ((lat >= 20) & (lat <= 56) & (lon >= -135) & (lon <= -55)).all()
    ):
        raise ValueError("Expected matching location vectors within CONUS")
    return _coordinates(lat, lon)


def _locations(ds, x, y, count):
    if (
        ds.count != count
        or ds.shape != (1059, 1799)
        or ds.transform.a != 3000
        or ds.transform.e != -3000
        or not np.allclose((ds.transform.c, ds.transform.f), (-2699020.14, 1588193.85), rtol=0, atol=1)
        or ds.transform.b
        or ds.transform.d
    ):
        raise ValueError("Unexpected HRRR grid")
    col, row = ~ds.transform * (x, y)
    coords = np.array([row - 0.5, col - 0.5])
    return coords


def sample_pair(raw, cycle, valid, latitude, longitude):
    """Sample on the native grid at cell centers, rotating to geographic east and north."""
    x, y, theta = _points(latitude, longitude)
    _verify_grid_vectors(raw)
    uv = []
    with MemoryFile(raw) as mem, mem.open() as ds:
        coords = _locations(ds, x, y, 2)
        for k, name in enumerate(("UGRD", "VGRD"), 1):
            tags = ds.tags(k)
            if (
                tags["GRIB_ELEMENT"] != name
                or tags["GRIB_SHORT_NAME"] != "10-HTGL"
                or tags["GRIB_UNIT"] != "[m/s]"
                or int(tags["GRIB_REF_TIME"]) != cycle.timestamp()
                or int(tags["GRIB_VALID_TIME"]) != valid.timestamp()
            ):
                raise ValueError("Inconsistent wind forecast metadata")
            v = map_coordinates(ds.read(k, masked=True).filled(np.nan), coords, order=1, cval=np.nan)
            if not (abs(v) <= 150).all():
                raise ValueError("No valid wind at a requested location")
            uv.append(v)
    u, v = uv
    return u * np.cos(theta) + v * np.sin(theta), v * np.cos(theta) - u * np.sin(theta)


def product_url(cycle, lead, bucket):
    return f"{BUCKETS[bucket]}/hrrr.{cycle:%Y%m%d}/conus/hrrr.t{cycle:%H}z.wrfsfcf{lead:02d}.grib2"


def _product(client, cycle, valid, cutoff, bucket):
    if bucket not in BUCKETS:
        raise ValueError("Unsupported forecast archive")
    if any(t.utcoffset() is None for t in (valid, cycle, cutoff)):
        raise ValueError("Offset-aware times required")
    cycle, valid, cutoff = (t.astimezone(timezone.utc) for t in (cycle, valid, cutoff))
    if any(t.minute or t.second or t.microsecond for t in (valid, cycle)):
        raise ValueError("Cycle and valid time must be on UTC hours")
    if cycle > cutoff:
        raise ValueError("Invalid cutoff")
    lead = (valid - cycle).total_seconds() / 3600
    if not lead.is_integer() or not 1 <= lead <= 48:
        raise ValueError("Unsupported forecast lead")
    url = product_url(cycle, int(lead), bucket)
    index = client.get(url + ".idx").raise_for_status().text
    return cycle, valid, cutoff, index, int(lead), url


def _read_range(client, url, cycle, cutoff, a, b):
    if not 0 <= a <= b < a + 16000000:
        raise ValueError("Invalid byte offsets")
    with client.stream("GET", url, headers={"Range": f"bytes={a}-{b}"}) as r:
        r.raise_for_status()
        if r.status_code != 206 or not r.headers.get("content-range", "").startswith(f"bytes {a}-{b}/"):
            raise ValueError("Requested range unavailable")
        try:
            published = parsedate_to_datetime(r.headers.get("last-modified", ""))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Missing forecast publication") from exc
        if published.utcoffset() is None or not cycle <= published <= cutoff:
            raise ValueError("Original forecast publication unverified at cutoff")
        body = bytearray()
        for chunk in r.iter_bytes():
            if len(chunk) > b - a + 1 - len(body):
                raise ValueError("Oversized GRIB response")
            body.extend(chunk)
        raw = bytes(body)
        if len(raw) != b - a + 1:
            raise ValueError("Incomplete GRIB response")
        return raw, published, r.headers.get("etag")


def snapshot(client, cycle, valid, cutoff, latitude, longitude, *, bucket="aws"):
    """Use HTTP range reads only. Fail closed on dates, units and publication evidence."""
    cycle, valid, cutoff, index, lead, url = _product(client, cycle, valid, cutoff, bucket)
    raw, published, _ = _read_range(client, url, cycle, cutoff, *wind_range(index, cycle, lead))
    east, north = sample_pair(raw, cycle, valid, latitude, longitude)
    return WindSnapshot(cycle, valid, published, url, hashlib.sha256(raw).hexdigest(), east, north)


def grid_archive(client, cycle, start, lat, lon, cell, hours, *, bucket="aws"):
    """Build a 65-square wind-only archive without any post-start publication."""
    if start.utcoffset() is None or cycle.utcoffset() is None:
        raise ValueError("An offset is required")
    start = start.astimezone(timezone.utc)
    cycle = cycle.astimezone(timezone.utc)
    valid = start.replace(minute=0, second=0, microsecond=0)
    if (
        cell not in (40, 120)
        or not 1 <= hours <= 12
        or not 32 <= lat <= 42.2
        or not -125 <= lon <= -113.8
        or start - cycle < timedelta(hours=3)
    ):
        raise ValueError("Unsupported tile, cycle or duration")
    delta = (np.arange(65) - 32) * cell / 111320
    longitude, latitude = np.meshgrid(lon + delta / np.cos(np.radians(lat)), lat - delta)
    rows = [
        snapshot(client, cycle, valid + timedelta(hours=h), start, latitude.ravel(), longitude.ravel(), bucket=bucket)
        for h in range(hours)
    ]
    return dict(
        format="hrrr-wind-v1",
        lat=lat,
        lon=lon,
        cell=cell,
        cycle=cycle.isoformat(),
        cutoff=start.isoformat(),
        published=[r.published.isoformat() for r in rows],
        valid=[r.valid.isoformat() for r in rows],
        source=[r.source for r in rows],
        sha256=[r.checksum for r in rows],
        east=np.stack([r.east.reshape(65, 65) for r in rows]),
        north=np.stack([r.north.reshape(65, 65) for r in rows]),
    )


@dataclass(frozen=True)
class WaterForcing:
    issued: datetime
    valid: datetime
    published: datetime
    source: str
    temperature_checksum: str
    precipitation_checksum: str
    temperature_c: np.ndarray
    precipitation_mm: np.ndarray


def _surface_range(index, cycle, lead, temperature):
    # Daily cumulative precipitation often appears next to the one-hour field.
    spec = (
        ["TMP", "2 m above ground", f"{lead} hour fcst"]
        if temperature
        else ["APCP", "surface", f"{lead - 1}-{lead} hour acc fcst"]
    )
    matches = []
    rows = [line.split(":") for line in index.splitlines() if line.strip()]
    for r, s in zip(rows, rows[1:]):
        if r[2:6] == [f"d={cycle:%Y%m%d%H}", *spec]:
            matches.append((int(r[1]), int(s[1]) - 1))
    if len(matches) != 1:
        raise ValueError("Expected one hourly HRRR surface field")
    return matches[0]


def _sample_surface(raw, x, y, cycle, valid, temperature):
    expected = ("TMP", "2-HTGL", "[C]") if temperature else ("APCP01", "0-SFC", "[kg/(m^2)]")
    with MemoryFile(raw) as mem, mem.open() as ds:
        coords = _locations(ds, x, y, 1)
        tags = ds.tags(1)
        if (
            tuple(tags[k] for k in ("GRIB_ELEMENT", "GRIB_SHORT_NAME", "GRIB_UNIT")) != expected
            or int(tags["GRIB_REF_TIME"]) != cycle.timestamp()
            or int(tags["GRIB_VALID_TIME"]) != valid.timestamp()
        ):
            raise ValueError("Inconsistent hourly weather metadata")
        field = map_coordinates(ds.read(1, masked=True).filled(np.nan), coords, order=1, cval=np.nan)
    lo, hi = (-90, 65) if temperature else (0, 1000)
    if not ((lo <= field) & (field <= hi)).all():
        raise ValueError("Invalid HRRR surface field at location")
    return field


def water_forcing(client, cycle, valid, cutoff, latitude, longitude, *, bucket="gcs"):
    """Sample 2 m temperature and the precipitation accumulation ending at valid."""
    x, y, _ = _points(latitude, longitude)
    cycle, valid, cutoff, index, lead, url = _product(client, cycle, valid, cutoff, bucket)
    fields = []
    checksums = []
    versions = set()
    for temperature in (True, False):
        offsets = _surface_range(index, cycle, lead, temperature)
        raw, published, etag = _read_range(client, url, cycle, cutoff, *offsets)
        if not etag:
            raise ValueError("Missing product version")
        versions.add((published, etag))
        fields.append(_sample_surface(raw, x, y, cycle, valid, temperature))
        checksums.append(hashlib.sha256(raw).hexdigest())
    if len(versions) != 1:
        raise ValueError("HRRR changed between field downloads")
    return WaterForcing(cycle, valid, published, url, *checksums, *fields)


@dataclass(frozen=True)
class FireWeather(WindSnapshot):
    temperature_c: np.ndarray
    temperature_checksum: str


def fire_weather(client, cycle, valid, cutoff, latitude, longitude, *, bucket="gcs"):
    """Read co-located, time-matched 10 m wind vectors and 2 m air temperature."""
    x, y, _ = _points(latitude, longitude)
    cycle, valid, cutoff, index, lead, url = _product(client, cycle, valid, cutoff, bucket)
    uv, published, etag = _read_range(client, url, cycle, cutoff, *wind_range(index, cycle, lead))
    raw, stamp, tag = _read_range(client, url, cycle, cutoff, *_surface_range(index, cycle, lead, True))
    if not etag or etag != tag or published != stamp:
        raise ValueError("Expected matching forecast product versions")
    east, north = sample_pair(uv, cycle, valid, latitude, longitude)
    temp = _sample_surface(raw, x, y, cycle, valid, True)
    return FireWeather(
        cycle, valid, published, url, hashlib.sha256(uv).hexdigest(), east, north, temp, hashlib.sha256(raw).hexdigest()
    )
