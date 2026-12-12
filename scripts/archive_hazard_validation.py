"""Refresh the offline hour-by-hour HRRR and ASOS validation panel. See docs/hazard-validation.md."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import numpy as np
from numcodecs import blosc

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archive_weather import IEM, ZARR, grid_xy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "data" / "hazards"
# Fixed statewide panel for every cycle. Include a window one week later regardless of weather.
STATIONS = (
    "SMF",
    "SFO",
    "SJC",
    "FAT",
    "BLU",
    "RDD",
    "BFL",
    "BUR",
    "VNY",
    "LAX",
    "ONT",
    "RAL",
    "SAN",
    "PSP",
    "SNA",
    "SBA",
    "OXR",
    "MRY",
    "STS",
    "SMX",
)
EVENTS = (
    ("2022090612", "September heat"),
    ("2022090718", "September overnight heat"),
    ("2023010906", "January atmospheric river"),
    ("2023082012", "Tropical storm Hilary"),
    ("2024020500", "Southern California storm"),
    ("2024070612", "July heat"),
    ("2024070718", "July overnight heat"),
    ("2024112006", "Northern California rain"),
    ("2025010712", "Santa Ana winds"),
    # Expanded rain sample after the initial panel returned six station-hours over the rain threshold.
    ("2022123112", "New Year's Eve storm"),
    ("2023022412", "February winter storm"),
)
VARIABLES = (
    "2m_above_ground/TMP",
    "2m_above_ground/RH",
    "10m_above_ground/UGRD",
    "10m_above_ground/VGRD",
    "surface/APCP_1hr_acc_fcst",
)
LEADS = range(5, 25)
UTC = timezone.utc
HOUR = timedelta(hours=1)


class Reader:
    def __init__(self, cache, client):
        self.cache = cache
        self.client = client

    def read(self, url, head=False):
        key = hashlib.sha256(url.encode()).hexdigest()
        path = self.cache / key if self.cache else None
        if path and path.exists():
            return path.read_bytes()
        for delay in (0, 1, 4, 10):
            time.sleep(delay)
            try:
                # Retry the same NOAA object through the regional S3 hostname on transient gateway errors.
                endpoint = url.replace(".s3.amazonaws.com/", ".s3.us-east-1.amazonaws.com/") if head and delay else url
                response = self.client.request("HEAD" if head else "GET", endpoint)
                response.raise_for_status()
                result = response.headers["Last-Modified"].encode() if head else response.content
                if path:
                    path.write_bytes(result)
                return result
            except httpx.HTTPError:
                if delay == 10:
                    raise


def station_data(reader, cycle):
    params = dict(
        station=STATIONS,
        data=["tmpf", "relh", "sknt", "p01i", "metar"],
        sts=(cycle - 21 * HOUR).strftime("%Y-%m-%dT%H:00Z"),
        ets=(cycle + 25 * HOUR).strftime("%Y-%m-%dT%H:00Z"),
        tz="UTC",
        format="onlycomma",
        report_type=3,
        missing="M",
        trace="T",
        latlon="yes",
        elev="yes",
    )
    url = str(httpx.URL(IEM + "/cgi-bin/request/asos.py", params=params))
    sites, records = {}, {}
    for row in csv.DictReader(reader.read(url).decode().splitlines()):
        station = row["station"]
        if station not in STATIONS:
            raise ValueError("Station mismatch")
        sites[station] = [float(row["lat"]), float(row["lon"]), float(row["elevation"])]
        stamp = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        valid = (stamp + timedelta(minutes=30)).replace(minute=0)
        offset = abs((stamp - valid).total_seconds())
        if offset > 900:
            continue
        try:
            values = [
                round((float(row["tmpf"]) - 32) / 1.8, 4),
                float(row["relh"]),
                round(float(row["sknt"]) * 1852 / 3600, 4),
                round(float(0 if row["p01i"] == "T" else row["p01i"]) * 25.4, 4),
            ]
        except ValueError:
            continue
        if not valid_weather(values):
            continue
        record = (offset, stamp, values, "$" in row["metar"], row["p01i"] == "T")
        key = (station, valid)
        if key not in records or record[:2] < records[key][:2]:
            records[key] = record
    if len(sites) < len(STATIONS) - 2:
        raise ValueError("Incomplete station catalogue")
    return url, sites, records


def valid_weather(values):
    t, h, w, p = values
    return -60 <= t <= 60 and 0 <= h <= 100 and 0 <= w <= 100 and 0 <= p <= 500


def collect(reader, pool, cycle, label):
    start = cycle + 3 * HOUR
    url, sites, records = station_data(reader, cycle)
    root = f"{ZARR}/{cycle:%Y%m%d}/{cycle:%Y%m%d_%H}z_fcst.zarr/"
    upstream = (
        "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
        f"hrrr.{cycle:%Y%m%d}/conus/hrrr.t{cycle:%H}z.wrfsfcf" + "{lead:02d}.grib2"
    )

    def published(lead):
        stamp = parsedate_to_datetime(reader.read(upstream.format(lead=lead), head=True).decode())
        if not cycle <= stamp <= start:
            raise ValueError(f"Forecast unavailable at cutoff for {cycle}, lead {lead}, published {stamp}")
        return stamp.isoformat()

    publication = dict(zip(LEADS, pool.map(published, LEADS)))

    def meta(key):
        cfg = json.loads(reader.read(root + key + "/.zarray"))
        if cfg["order"] != "C" or cfg["compressor"]["id"] != "blosc":
            raise ValueError("Unexpected Zarr representation")
        return cfg

    def array(key, chunk, settings=None):
        cfg = settings or meta(key)
        return np.frombuffer(blosc.decompress(reader.read(root + key + "/" + chunk)), dtype=cfg["dtype"]).reshape(
            cfg["chunks"]
        )

    first = "2m_above_ground/TMP/projection_"
    xs, ys = pool.map(lambda d: array(first + d + "_coordinate", "0"), ("x", "y"))
    index = {}
    for station, (lat, lon, elevation) in sites.items():
        x, y, _ = grid_xy(lat, lon)
        i, j = int(np.argmin(abs(xs - x))), int(np.argmin(abs(ys - y)))
        km = round(math.hypot(xs[i] - x, ys[j] - y) / 1000, 3)
        if km > 2.15:
            raise ValueError("Outside HRRR grid")
        index[station] = (f"0.{j // 150}.{i // 150}", i, j, km)

    def info(variable):
        key = variable + "/" + variable
        cfg = meta(key)
        if cfg["chunks"][1:] != [150, 150]:
            raise ValueError("Unexpected HRRR tile")
        clock = list(array(variable + "/time", "0"))
        rows = [clock.index((cycle + lead * HOUR).timestamp() / 3600) for lead in LEADS]
        return key, cfg, rows

    grid = dict(zip(VARIABLES, pool.map(info, VARIABLES)))

    def extract(task):
        variable, chunk = task
        key, cfg, rows = grid[variable]
        arr = array(key, chunk, cfg)
        return {
            s: arr[rows, j % 150, i % 150].astype(float).tolist() for s, (k, i, j, _) in index.items() if k == chunk
        }

    tasks = [(v, c) for v in VARIABLES for c in sorted({r[0] for r in index.values()})]
    forecast = dict(zip(tasks, pool.map(extract, tasks)))
    rows = []
    for station in sorted(index):
        chunk, i, j, km = index[station]
        series = [forecast[v, chunk][station] for v in VARIABLES]
        for lead, (temp, rh, u, v, rain) in zip(LEADS, zip(*series)):
            valid = cycle + lead * HOUR
            current = records.get((station, valid))
            prior = records.get((station, valid - 24 * HOUR))
            values = [round(temp - 273.15, 4), rh, round(math.hypot(u, v), 4), rain]
            if not valid_weather(values) or current is None or prior is None:
                continue
            rows.append(
                [
                    cycle.isoformat(),
                    station,
                    lead,
                    valid.isoformat(),
                    current[1].isoformat(),
                    prior[1].isoformat(),
                    int(current[3]),
                    int(current[4]),
                    int(prior[3]),
                    *values,
                    *current[2],
                    *prior[2],
                ]
            )
    print(cycle, label, len(rows), len(tasks), flush=True)
    return dict(
        label=label,
        cycle=cycle.isoformat(),
        cutoff=start.isoformat(),
        published=publication,
        observations=url,
        forecast=root,
        upstream=upstream,
        sites=sites,
        grid=index,
    ), rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="Optional local response cache for interrupted downloads")
    args = parser.parse_args()
    if args.cache:
        args.cache.mkdir(exist_ok=True, parents=True)
    events = []
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(
        ["cycle", "station", "lead", "valid", "observed", "previous", "maintenance", "trace", "prior_maintenance"]
        + [k + "_" + name for k in ("forecast", "observed", "previous") for name in ("temp", "rh", "wind", "rain")]
    )
    with httpx.Client(timeout=30, follow_redirects=True) as client, ThreadPoolExecutor(max_workers=6) as pool:
        reader = Reader(args.cache, client)
        for key, label in EVENTS:
            for offset in (0, 7):
                cycle = datetime.strptime(key, "%Y%m%d%H").replace(tzinfo=UTC) + timedelta(days=offset)
                metadata, rows = collect(reader, pool, cycle, label + (" + 7 days" if offset else ""))
                events.append(metadata)
                writer.writerows(rows)
    raw = stream.getvalue().encode()
    manifest = dict(events=events, stations=STATIONS, leads=list(LEADS), sha256=hashlib.sha256(raw).hexdigest())
    ROOT.mkdir(exist_ok=True)
    (ROOT / "forecast_pairs.csv.gz").write_bytes(gzip.compress(raw, mtime=0))
    (ROOT / "forecast_events.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
