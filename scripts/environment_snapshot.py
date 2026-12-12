"""Collect small, reproducible-format examples. Run as python -m scripts.environment_snapshot."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from src.data_ingestion import environment as env

SITES = [(34.1408, -118.8062), (39.8103, -121.4358), (37.898045, -119.258808)]
SATELLITES = {"goes": "2025-01-07T22:05:00+00:00", "glm": "2024-07-13T23:01:00+00:00"}
OUT = env.config.data_dir / "environment"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--viirs", type=Path, help="Optional archived VIIRS rows with original FIRMS headers")
    args = parser.parse_args()
    now = datetime.now(env.UTC)
    rows = {k: [] for k in env.SOURCES}
    urls = {}

    def load(k):
        if k in SATELLITES:
            url = env.S3 + env._satellite_key(k, datetime.fromisoformat(SATELLITES[k]))
            urls[k] = url
            # Use granule creation time as the earliest possible product availability.
            stamp = datetime.strptime(url[-17:-3], "%Y%j%H%M%S%f").replace(tzinfo=env.UTC)
            for obs in env.satellite(k, env._read(url)):
                obs["available_at"] = stamp.isoformat()
                rows[k].append(obs)
        elif k == "treatment":
            rows[k] = env._arc(k, 34.230949, -118.791157, 50, now)
        elif k == "scar":
            # The separate local FRAP polygon lookup also works throughout the archive.
            rows[k] = env._arc(k, 34.072, -118.542, 50, now)
        else:
            for lat, lon in SITES:
                records = env.fetch(k, lat, lon, 65, int(now.timestamp() // 60))
                for r in env._select(k, records, lat, lon, 65, now, False)[:16]:
                    rows[k].append({key: v for key, v in r.items() if key not in {"distance_km", "age_hours", "fresh"}})

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(load, rows))
    if args.viirs:
        # Keep a compact subset of genuine NOAA-20/Suomi records in each 2018 replay.
        archive = env.firms(args.viirs.read_bytes())
        for lat, lon in SITES[:2]:
            matches = env._select("firms", archive, lat, lon, 24, now, False)
            for r in matches[:50]:
                rows["firms"].append({k: v for k, v in r.items() if k not in {"distance_km", "age_hours", "fresh"}})
        urls["viirs"] = (
            "https://firms.modaps.eosdis.nasa.gov/data/country/viirs-jpss1/2018/viirs-jpss1_2018_United_States.csv"
        )
        urls["snpp"] = (
            "https://firms.modaps.eosdis.nasa.gov/data/country/viirs-snpp/2018/viirs-snpp_2018_United_States.csv"
        )
    print({k: len(v) for k, v in rows.items()})
    rows["_sources"] = {
        "retrieved": now.isoformat(),
        "satellite_archives": urls,
        "station_catalogue": "https://cdec.water.ca.gov/dynamicapp/staMeta?station_id=STATION_ID",
        "endpoints": {k: s[1] for k, s in env.SOURCES.items()},
    }
    (OUT / "snapshot.json").write_text(
        json.dumps(rows, allow_nan=False, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
