"""Capture recent wood probe reports or build an offline observation history from saved receipts."""

import argparse
import csv
import json
from pathlib import Path

import httpx

from scripts.pin_observations import HISTORY
from src.data_ingestion.wood_archive import capture, history, readings


def build(output, receipts):
    versions = history(json.loads(path.read_bytes()) for path in receipts)
    output.mkdir()
    saved = set()
    with (output / "versions.csv").open("x", newline="", encoding="utf-8") as handle:
        log = csv.writer(handle, lineterminator="\n")
        log.writerow(HISTORY)
        for (stream, key), row in versions.items():
            if row.sha256 not in saved:
                with (output / (row.sha256 + ".json")).open("xb") as f:
                    f.write(row.payload)
                saved.add(row.sha256)
            log.writerow(
                [
                    stream,
                    key,
                    json.loads(row.payload)["observed"],
                    row.available.isoformat(),
                    row.expires.isoformat() if row.expires else "",
                    row.sha256,
                ]
            )
    print(f"{len(versions)} valid editions in {output}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("capture", help="Make one IEM HADS request for up to 20 stations")
    fetch.add_argument("stations", nargs="+")
    fetch.add_argument("--hours", type=int, default=6)
    fetch.add_argument("--output", type=Path, required=True, help="New receipt JSON file")
    index = commands.add_parser("history", help="Build an offline directory for scripts.pin_observations")
    index.add_argument("receipts", nargs="+", type=Path)
    index.add_argument("--output", type=Path, required=True, help="New directory for CSV and measurement files")
    args = p.parse_args(argv)
    if args.output.exists():
        p.error("Choose a new output path")
    try:
        if args.command == "history":
            build(args.output, args.receipts)
        else:
            with httpx.Client(timeout=30) as client:
                receipt = capture(client, args.stations, args.hours)
            with args.output.open("x", encoding="utf-8") as f:
                json.dump(receipt, f, indent=2)
                f.write("\n")
            stamp, reports = readings(receipt)
            print(f"{sum(x is not None for x in reports.values())} readings received locally at {stamp.isoformat()}")
    except (OSError, ValueError, TypeError, KeyError, csv.Error, httpx.HTTPError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
