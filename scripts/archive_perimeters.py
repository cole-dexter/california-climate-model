"""Capture one public WFIGS incident query or replay local receipts without network access."""

import argparse
import json
from pathlib import Path

import httpx

from scripts.observation_history import export_editions
from src.data_ingestion.perimeter_archive import capture, history, snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("capture", help="One request for a public IRWIN incident ID")
    fetch.add_argument("incident")
    fetch.add_argument("--output", required=True, type=Path, help="New local receipt file")
    index = commands.add_parser("history", help="Turn complete snapshots into a local version history")
    index.add_argument("receipts", nargs="+", type=Path)
    index.add_argument("--output", required=True, type=Path, help="New directory for CSV and GeoJSON features")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Choose a new output path")
    try:
        if args.command == "history":
            rows = history(json.loads(p.read_bytes()) for p in args.receipts)
            export_editions(args.output, rows)
            return
        with httpx.Client(timeout=45) as client:
            doc = capture(client, args.incident)
        data = snapshot(doc)
        with args.output.open("x", encoding="utf-8") as sink:
            json.dump(doc, sink)
            sink.write("\n")
        print(
            f"{data.stream} received locally at {data.received.isoformat()}. "
            f"{data.eligible} of {data.total} features passed the time checks."
        )
    except (OSError, ValueError, OverflowError, TypeError, KeyError, httpx.HTTPError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
