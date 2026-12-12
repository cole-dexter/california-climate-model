"""Refresh the compact, offline benchmark weather archive. See docs/historical-weather.md."""

import argparse
import csv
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

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT))
from src.data_ingestion.historical_weather import HOUR, PACIFIC, SOURCES  # noqa: E402

UTC = timezone.utc
IEM = "https://mesonet.agron.iastate.edu"
NETWORK = IEM + "/geojson/network/CA_ASOS.geojson"
ZARR = "https://hrrrzarr.s3.amazonaws.com/sfc"
# CAL FIRE's Date Started, local time. Additional agency pages outside benchmark_timing.csv.
EXTRA_STARTS = {
    "camp_fire_2018": ("2018-11-08T06:33", "2018/11/8/camp-fire"),
    "woolsey_fire_2018": ("2018-11-08T14:24", "2018/11/8/woolsey-fire"),
    "thomas_fire_2017": ("2017-12-04T18:28", "2017/12/4/thomas-fire"),
    "valley_fire_2015": ("2015-09-12T13:24", "2015/9/12/valley-fire"),
    "glass_fire_2020": ("2020-09-27T08:48", "2020/9/27/glass-fire"),
    "mckinney_fire_2022": ("2022-07-29T14:16", "2022/7/29/mckinney-fire"),
}


def metadata(bm, timing, mode):
    case = bm["id"]
    start = datetime.fromisoformat(bm["date"]).replace(tzinfo=PACIFIC, hour=(24 - bm["run_hours"]) // 2)
    item = dict(
        source=SOURCES[mode],
        timing="date_only",
        site=[bm["latitude"], bm["longitude"]],
        reason="Calendar window only. Event start time unverified.",
    )
    if case in EXTRA_STARTS:
        stamp, path = EXTRA_STARTS[case]
        start = datetime.fromisoformat(stamp).replace(tzinfo=PACIFIC)
        item.update(timing="documented", timing_url="https://www.fire.ca.gov/incidents/" + path, reason=None)
    elif case in timing:
        actual = datetime.fromisoformat(timing[case]["cal_fire_start"])
        item["timing_url"] = timing[case]["incident_url"]
        if actual.date().isoformat() == bm["date"]:
            start = actual
            item.update(timing="documented", reason=None)
        else:
            item["reason"] = "Agency start predates benchmark. Using calendar window only."
    if mode == "observed":
        item["site_elevation_m"] = bm["elevation_m"]
    item["start_time"] = start.isoformat()
    return item


def distance(lat, lon, y, x):
    a = math.sin(math.radians(y - lat) / 2) ** 2
    a += math.cos(math.radians(lat)) * math.cos(math.radians(y)) * math.sin(math.radians(x - lon) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def station_row(row, stamp):
    observed = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
    direction = row["drct"]
    flags = []
    if direction == "M" and ("VRB" in row["metar"] or float(row["sknt"]) == 0):
        direction = "0"
        flags.append("direction_unspecified")
    if "$" in row["metar"]:
        flags.append("maintenance_indicator")
    rain = row["p01i"]
    if rain == "T":
        rain = "0"
        flags.append("trace")
    return dict(
        valid=stamp.isoformat(),
        observed=observed.isoformat(),
        flags=flags,
        temperature=round((float(row["tmpf"]) - 32) * 5 / 9, 3),
        humidity=float(row["relh"]),
        wind_speed=round(float(row["sknt"]) * 1852 / 3600, 3),
        wind_direction=float(direction),
        precipitation=round(float(rain) * 25.4, 3),
    )


def observations(client, network, start, times, meta):
    choices = []
    for station in network:
        info = station["properties"]
        x, y = station["geometry"]["coordinates"]
        km = distance(*meta["site"], y, x)
        if km <= 80 and (info["archive_begin"] or "1800") <= start.date().isoformat() <= (
            info["archive_end"] or "9999"
        ):
            choices.append((km, station["id"], y, x, info["elevation"]))
    choices.sort()
    params = dict(
        station=[s[1] for s in choices[:12]],
        data=["tmpf", "relh", "drct", "sknt", "p01i", "metar"],
        sts=(times[0] - HOUR).strftime("%Y-%m-%dT%H:00Z"),
        ets=(times[-1] + HOUR).strftime("%Y-%m-%dT%H:00Z"),
        tz="UTC",
        format="onlycomma",
        report_type=3,
        missing="M",
        trace="T",
    )
    if not choices:
        raise ValueError("No station within 80 km")
    for delay in (1.5, 4, 10, 20):
        time.sleep(delay)
        response = client.get(IEM + "/cgi-bin/request/asos.py", params=params)
        if response.status_code != 429:
            break
    response.raise_for_status()
    meta["url"] = str(response.url)
    by_station, missing_wind = {}, {}
    for row in csv.DictReader(response.text.splitlines()):
        dt = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        hour = (dt + timedelta(minutes=30)).replace(minute=0)
        if hour not in times or abs(hour - dt) > timedelta(minutes=20):
            continue
        try:
            record = station_row(row, hour)
        except ValueError:  # Missing essential measurement. Do not fill using a profile.
            if row["sknt"] == "M":
                missing_wind[row["station"], hour] = row
            continue
        reports = by_station.setdefault(row["station"], {})
        if hour not in reports or abs(dt - hour) < abs(datetime.fromisoformat(reports[hour]["observed"]) - hour):
            reports[hour] = record

    # Eliminate unusually large elevation mismatches when a closer vertical
    # match exists nearby. Always keep the same station throughout a case.
    choices = sorted(choices, key=lambda c: abs(c[4] - meta["site_elevation_m"]) > 1000)

    for km, code, lat, lon, elevation in choices:
        available = by_station.get(code, {})
        if len(available) == len(times) - 1:
            gap = next(t for t in times if t not in available)
            row = missing_wind.get((code, gap))
            if row:
                wind = client.get(
                    IEM + "/cgi-bin/request/asos1min.py",
                    params=dict(
                        station=code,
                        vars=["drct", "sknt"],
                        sts=gap.strftime("%Y-%m-%dT%H:00Z"),
                        ets=gap.strftime("%Y-%m-%dT%H:01Z"),
                        sample="1min",
                        what="download",
                        tz="UTC",
                    ),
                ).raise_for_status()
                for m in csv.DictReader(wind.text.splitlines()):
                    if m["station"] == code and m["valid(UTC)"] == gap.strftime("%Y-%m-%d %H:%M"):
                        try:
                            available[gap] = station_row({**row, "sknt": m["sknt"], "drct": m["drct"]}, gap)
                        except ValueError:
                            continue
                        available[gap]["flags"].append("wind_from_exact_minute")
                        meta["wind_url"] = str(wind.url)
        if all(t in available for t in times):
            meta.update(
                station=code,
                distance_km=round(km, 2),
                station_latitude=lat,
                station_longitude=lon,
                station_elevation_m=elevation,
                station_network=NETWORK,
                nearest_km=round(min(choices)[0], 2),
            )
            return [available[t] for t in times]
    raise ValueError("No complete station series within 80 km")


def grid_xy(lat, lon):
    """HRRR Lambert conformal projection and grid convergence (radians)."""
    phi, phi0 = math.radians(lat), math.radians(38.5)
    n = math.sin(phi0)
    theta = n * math.radians(lon + 97.5)
    rho0 = 6371229 * math.cos(phi0) / n
    rho = rho0 * (math.tan(math.pi / 4 + phi0 / 2) / math.tan(math.pi / 4 + phi / 2)) ** n
    return rho * math.sin(theta), rho0 - rho * math.cos(theta), theta


def forecast(client, start, times, meta):
    """Extract just the HRRR-Zarr tile containing this fire. No analyses or later cycles."""
    from numcodecs import blosc

    cutoff = start - 3 * HOUR
    cycle = cutoff.replace(hour=(cutoff.hour // 6) * 6, minute=0)
    root = f"{ZARR}/{cycle:%Y%m%d}/{cycle:%Y%m%d_%H}z_fcst.zarr/"
    upstream = (
        "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
        f"hrrr.{cycle:%Y%m%d}/conus/hrrr.t{cycle:%H}z.wrfsfcf" + "{lead:02d}.grib2"
    )
    # Check NOAA's *original* GRIB publication times. Utah's derivative tiles
    # may have been regenerated later with a different floating point precision.
    publication = {}
    for valid in times:
        lead = (valid - cycle) // HOUR
        response = client.head(upstream.format(lead=lead)).raise_for_status()
        issued = parsedate_to_datetime(response.headers["Last-Modified"])
        if not cycle <= issued <= start:
            raise ValueError("No evidence source HRRR file was available by incident start")
        publication[str(lead)] = issued.isoformat()
    meta.update(
        url=root,
        upstream=upstream,
        cycle_time=cycle.isoformat(),
        published=publication,
        issue_time=max(publication.values()),
    )

    def array(key, chunk):
        settings = client.get(root + key + "/.zarray").raise_for_status().json()
        response = client.get(root + key + "/" + chunk).raise_for_status()
        if settings["order"] != "C" or settings["compressor"]["id"] != "blosc":
            raise ValueError("Unexpected Zarr encoding")
        data = np.frombuffer(blosc.decompress(response.content), dtype=settings["dtype"])
        return data.reshape(settings["chunks"])

    x, y, angle = grid_xy(*meta["site"])
    first = "2m_above_ground/TMP/"
    xs = array(first + "projection_x_coordinate", "0")
    ys = array(first + "projection_y_coordinate", "0")
    i, j = int(np.argmin(abs(xs - x))), int(np.argmin(abs(ys - y)))
    distance_m = math.hypot(xs[i] - x, ys[j] - y)
    if distance_m > 2150:
        raise ValueError("Outside HRRR grid")
    key = f"0.{j // 150}.{i // 150}"
    meta.update(grid_x=i, grid_y=j, distance_km=round(distance_m / 1000, 3), chunk=key)

    def sample(variable):
        data = array(f"{variable}/{variable}", key)
        clock = array(variable + "/time", "0")
        if data.shape[1:] != (150, 150) or len(data) != len(clock):
            raise ValueError("Unrecognized HRRR forecast grid")
        hours = [list(clock).index(t.timestamp() / 3600) for t in times]
        return data[hours, j % 150, i % 150].astype(float).tolist()

    temperature = sample("2m_above_ground/TMP")
    humidity = sample("2m_above_ground/RH")
    u10, v10 = sample("10m_above_ground/UGRD"), sample("10m_above_ground/VGRD")
    rain = sample("surface/APCP_1hr_acc_fcst")
    return [
        dict(
            valid=stamp.isoformat(),
            temperature=round(t - 273.15, 3),
            humidity=round(rh, 3),
            wind_speed=round(math.hypot(u, v), 3),
            wind_direction=round(math.degrees(math.atan2(-u, -v) + angle) % 360, 2),
            precipitation=round(p, 3),
        )
        for stamp, t, rh, u, v, p in zip(times, temperature, humidity, u10, v10, rain)
    ]


def compact(archive):
    """Format one compact JSON weather sample per line for reviewable changes."""
    blocks = []
    for key, case in archive["cases"].items():
        header = json.dumps(key) + ':{"metadata":' + json.dumps(case["metadata"])
        if "error" in case:
            blocks.append(header + ',"error":' + json.dumps(case["error"]) + "}")
        else:
            rows = ",\n".join(json.dumps(r, allow_nan=False) for r in case["rows"])
            blocks.append(header + ',"rows":[\n' + rows + "\n]}")
    return '{"cases":{\n' + ",\n".join(blocks) + "\n}}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=SOURCES)
    args = parser.parse_args()
    timing = {row["id"]: row for row in csv.DictReader((DATA / "benchmark_timing.csv").read_text().splitlines())}
    benchmarks = json.loads((DATA / "california_wildfire_benchmarks.json").read_text())["benchmarks"]
    cases = [b for b in benchmarks if not b["id"].endswith("_control")]

    def process(bm):
        meta = metadata(bm, timing, args.mode)
        start = datetime.fromisoformat(meta["start_time"]).astimezone(UTC)
        times = [start.replace(minute=0) + (n + 1) * HOUR for n in range(bm["run_hours"])]
        if args.mode == "forecast" and (meta["timing"] != "documented" or start.year < 2021):
            return None
        try:
            if args.mode == "observed":
                rows = observations(client, network, start, times, meta)
            else:
                rows = forecast(client, start, times, meta)
            print(bm["id"], meta.get("station") or meta.get("cycle_time"), len(rows), flush=True)
            return {"metadata": meta, "rows": rows}
        except ValueError as err:
            print(bm["id"], str(err), flush=True)
            return {"metadata": meta, "error": str(err)}

    with httpx.Client(timeout=35) as client:
        network = client.get(NETWORK).raise_for_status().json()["features"] if args.mode == "observed" else []
        with ThreadPoolExecutor(max_workers=1 if args.mode == "observed" else 3) as pool:
            results = dict(zip((bm["id"] for bm in cases), pool.map(process, cases)))
    archive = {"cases": {key: value for key, value in results.items() if value}}
    missing = [key for key, result in archive["cases"].items() if "error" in result]
    if missing:
        raise SystemExit(f"Refresh incomplete for {', '.join(missing)}. Existing archive preserved.")
    path = DATA / "historical_weather" / (args.mode + ".json")
    path.parent.mkdir(exist_ok=True)
    # Keep one weather hour per line for useful review diffs.
    path.write_text(compact(archive), encoding="utf-8")


if __name__ == "__main__":
    main()
