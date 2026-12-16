"""Save HRRR wind initialization, valid times and object dates for a local 65-cell tile."""

import argparse
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np

from src.data_ingestion.wind_archive import BUCKETS, grid_archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycle", type=datetime.fromisoformat)
    parser.add_argument("start", type=datetime.fromisoformat)
    parser.add_argument("lat", type=float)
    parser.add_argument("lon", type=float)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cell", type=int, choices=(40, 120), default=120)
    parser.add_argument("--hours", type=int, choices=range(1, 13), default=12)
    parser.add_argument("--bucket", choices=BUCKETS, default="gcs")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new path to keep existing local data intact")
    with httpx.Client(timeout=60) as client:
        fields = grid_archive(
            client, args.cycle, args.start, args.lat, args.lon, args.cell, args.hours, bucket=args.bucket
        )
    with args.output.open("xb") as handle:
        np.savez_compressed(handle, **fields)


if __name__ == "__main__":
    main()
