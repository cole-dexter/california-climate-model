"""Reproduce the supplementary CAL FIRE updates and initial METARs used in report timing."""

import csv
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.archive_weather import DATA, HOUR, PACIFIC, UTC, station_row  # noqa: E402


def fetch(url):
    for wait in (1, 3, 9):
        response = httpx.get(url, timeout=35, follow_redirects=True)
        if response.status_code not in (429, 502, 503, 504):
            response.raise_for_status()
            return response.text
        time.sleep(wait)
    response.raise_for_status()


def prior_sample(meta):
    time.sleep(2)
    start = datetime.fromisoformat(meta["start_time"]).astimezone(UTC)
    url = httpx.URL(meta["url"]).copy_set_param("station", meta["station"])
    url = url.copy_set_param("sts", (start - 2 * HOUR).strftime("%Y-%m-%dT%H:00Z"))
    url = url.copy_set_param("ets", (start + HOUR).strftime("%Y-%m-%dT%H:00Z"))
    body = fetch(url)
    rows = []
    for row in csv.DictReader(body.splitlines()):
        stamp = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        if row["station"] == meta["station"] and start - HOUR <= stamp <= start:
            rows.append(station_row(row, stamp))
    return dict(station=meta["station"], url=str(url), sample=max(rows, key=lambda r: r["observed"]))


def parse_date(stamp, fmt):
    return datetime.strptime(stamp, fmt).replace(tzinfo=PACIFIC)


def updates(meta):
    start = datetime.fromisoformat(meta["start_time"])
    url = meta["timing_url"]
    body = fetch(url + "/updates")
    index = re.findall(r'href="([^"]+updates/[^"]*)">Update as of ([^<]*)<', body)
    reports = sorted((parse_date(t, "%B %d, %Y at %I:%M %p"), "https://www.fire.ca.gov" + u) for u, t in index)
    if not reports:
        return []
    actual = parse_date(re.search(r"Date Started</strong><br> ([^<]+)", fetch(url))[1], "%m/%d/%Y %I:%M %p")
    if start != actual:
        raise ValueError(f"Changed ignition date for {url}")
    chosen = set()
    for elapsed in (3, 6, 12, 18, 24):
        subset = [p for p in reports if start < p[0] <= start + elapsed * HOUR]
        if subset:
            chosen.add(subset[-1])
    return [validate_update(url, when, link) for when, link in sorted(chosen)]


@lru_cache(maxsize=128)
def validate_update(url, when, link):
    if not link.startswith(url + "/updates/"):
        raise ValueError(link)
    page = fetch(link)
    stamp = re.search(r"Incident Update on (.*?) [|]", page.split("</title>")[0])[1]
    if parse_date(stamp, "%m/%d/%Y at %I:%M %p") != when:
        raise ValueError(f"Update timestamp changed for {link}")
    acres = int(re.search(r"<dt>Size</dt>\s*<dd>([\d,]+)</dd>", page)[1].replace(",", ""))
    return dict(
        reported_at=when.isoformat(),
        reported_acres=acres,
        report_url=link,
        page_sha256=hashlib.sha256(page.encode()).hexdigest(),
    )


def verify_original(record):
    pages = {}
    for side in ("prior", "next"):
        link = record[side + "_url"]
        row = validate_update(record["incident_url"], datetime.fromisoformat(record[side + "_time"]), link)
        if row["reported_acres"] != int(record[side + "_acres"]):
            raise ValueError(f"Agency acreage has changed for {link}")
        pages[link] = row["page_sha256"]
    return pages


def supplements(meta, end, mode):
    from scripts.archive_weather import forecast

    start = datetime.fromisoformat(meta["start_time"]).astimezone(UTC)
    times = []
    last = datetime.fromisoformat(meta["archive_end"])
    while last < end:
        last += HOUR
        times.append(last)
    if not times:
        return {}
    if mode == "forecast":
        fields = {"site": meta["site"]}
        with httpx.Client(timeout=45) as client:
            rows = forecast(client, start, times, fields)
        return dict(cycle_time=fields["cycle_time"], published=fields["published"], url=fields["url"], rows=rows)
    time.sleep(2)
    url = httpx.URL(meta["url"]).copy_set_param("station", meta["station"])
    url = url.copy_set_param("sts", (times[0] - HOUR).strftime("%Y-%m-%dT%H:00Z"))
    url = url.copy_set_param("ets", (times[-1] + HOUR).strftime("%Y-%m-%dT%H:00Z"))
    body = fetch(url)
    rows = []
    for row in csv.DictReader(body.splitlines()):
        stamp = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        hour = (stamp + HOUR / 2).replace(minute=0)
        if row["station"] == meta["station"] and hour in times and abs(hour - stamp) <= HOUR / 3:
            rows.append(station_row(row, hour))
    if [row["valid"] for row in rows] != [h.isoformat() for h in times]:
        raise ValueError("Incomplete station weather extension")
    return dict(station=meta["station"], url=str(url), rows=rows)


def extension(item, record, mode):
    meta = {**item["metadata"], "archive_end": item["rows"][-1]["valid"]}
    return supplements(meta, datetime.fromisoformat(record["next_time"]), mode)


def main():
    db = json.loads((DATA / "historical_weather/observed.json").read_text())["cases"]
    timing = {r["id"]: r for r in csv.DictReader((DATA / "benchmark_timing.csv").read_text().splitlines())}
    documented = {k: v["metadata"] for k, v in db.items() if v["metadata"]["timing"] == "documented"}
    out = {"retrieved_utc": datetime.now(UTC).date().isoformat(), "no_indexed_updates": [], "cases": {}}
    with ThreadPoolExecutor(3) as pool:
        out["bracket_sha256"] = {
            url: digest for pages in pool.map(verify_original, timing.values()) for url, digest in pages.items()
        }
        results = pool.map(updates, documented.values())
        for key, records in zip(documented, results):
            meta = documented[key]
            if not records:
                out["no_indexed_updates"].append(key)
                continue
            start = datetime.fromisoformat(meta["start_time"])
            limit = start + len(db[key]["rows"]) * HOUR
            original = timing.get(key, {})
            additional = [
                row
                for row in records
                if row["report_url"] not in out["bracket_sha256"]
                and datetime.fromisoformat(row["reported_at"]) <= limit
            ]
            item = dict(
                incident_start=meta["start_time"],
                incident_url=meta["timing_url"],
                additional_reports=additional,
                initial=prior_sample(meta),
            )
            if original:
                for mode in ("observed", "forecast"):
                    item[mode] = extension(db[key], original, mode)
            out["cases"][key] = item
    path = DATA / "report_timing.json"
    if path.exists() and set(json.loads(path.read_text())["cases"]) - set(out["cases"]):
        raise ValueError("Lost existing updates. Existing archive preserved.")
    path.write_text(json.dumps(out, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
