"""Pin one observation version per scheduled stream and UTC issue, or audit a recorded selection."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.fire_risk.observation_value import ObservationVersion, latest_version

HISTORY = ("stream", "key", "observed", "available", "expires", "sha256")
SCHEDULE = ("stream", "issue")
SELECTION = (*SCHEDULE, "key", "sha256")
PIN = (*SELECTION, "observed", "available", "max_age_seconds", "processing_seconds")


def _clock(value: str) -> datetime:
    # fromisoformat gained support for a trailing Z in Python 3.11.
    stamp = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if stamp.utcoffset() is None:
        raise ValueError("Every timestamp needs a UTC offset")
    return stamp.astimezone(timezone.utc)


def _rows(path: Path, fields: tuple[str, ...]):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source, strict=True)
        if tuple(rows.fieldnames or ()) != fields:
            raise ValueError(f"{path.name} requires columns {','.join(fields)}")
        for row in rows:
            if None in row or None in row.values() or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*", row["stream"]):
                raise ValueError(f"Invalid row or stream in {path.name} at line {rows.line_num}")
            yield row


def pin(history: Path, schedule: Path, *, max_age: int, processing: int = 0):
    """Freeze a schedule using only observation editions valid at their own issue.

    The historical exit date is used only for eligibility. It cannot enter the
    predictor table. Missing versions always produce explicit blank selections.
    """
    age = timedelta(seconds=max_age)
    delay = timedelta(seconds=processing)
    if not timedelta() <= delay <= age:
        raise ValueError("Processing seconds must be between zero and maximum age")
    records = defaultdict(list)
    hashes = {}
    for row in _rows(history, HISTORY):
        name = row["stream"]
        if not re.fullmatch(r"0|[1-9][0-9]*", row["key"]) or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"]):
            raise ValueError("Expected a nonnegative integer key and a lowercase SHA-256 digest")
        key = int(row["key"])
        if (name, key) in hashes:
            raise ValueError("Duplicate version key in stream")
        hashes[name, key] = row["sha256"]
        item = ObservationVersion(
            key, _clock(row["observed"]), _clock(row["available"]), _clock(row["expires"]) if row["expires"] else None
        )
        if item.available < item.observed or (item.expires is not None and item.expires <= item.available):
            raise ValueError("Invalid observation chronology")
        records[name].append(item)

    output = {}
    for row in _rows(schedule, SCHEDULE):
        name, issue = row["stream"], _clock(row["issue"])
        identifier = (name, issue.isoformat())
        if identifier in output:
            raise ValueError("Duplicate issue in stream")
        version = latest_version(records.get(name, ()), issue, max_age=age, processing=delay)
        output[identifier] = (
            *identifier,
            str(version.key) if version else "",
            hashes[name, version.key] if version else "",
            version.observed.isoformat() if version else "",
            version.available.isoformat() if version else "",
            str(max_age),
            str(processing),
        )
    if not output:
        raise ValueError("Empty schedule")
    return [output[k] for k in sorted(output)]


def audit(pinned, used: Path) -> dict[str, int]:
    """Compare logged input keys and hashes, including abstentions, to a pinned schedule."""
    expected = {row[:2]: row[2:4] for row in pinned}
    seen = set()
    counts = dict(mismatched=0, extra=0, omitted=0)
    for row in _rows(used, SELECTION):
        key = row["stream"], _clock(row["issue"]).isoformat()
        if key in seen:
            raise ValueError("Duplicate logged issue in stream")
        seen.add(key)
        if key not in expected:
            counts["extra"] += 1
        elif (row["key"], row["sha256"]) != expected[key]:
            counts["mismatched"] += 1
    counts["omitted"] = len(expected.keys() - seen)
    return counts


def verify_files(pinned, directory: Path) -> int:
    """Re-read the local archive files selected by pin, including the receipt-dependent key."""
    from src.data_ingestion.receipts import Edition

    if not directory.is_dir():
        raise ValueError("Expected a local measurement directory")
    checked = set()
    for name, _, key, checksum, observed, available, *_ in pinned:
        identity = (name, key, checksum, observed, available)
        if not key or identity in checked:
            continue
        if not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Invalid measurement digest")
        path = directory / (checksum + ".json")
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Expected a measurement file for {name} key {key}")
        raw = path.read_bytes()
        edition = Edition(_clock(available), raw)
        if edition.sha256 != checksum or str(edition.key) != key:
            raise ValueError(f"Measurement bytes or receipt key differ for {name} key {key}")
        obj = json.loads(raw)
        if not isinstance(obj, dict) or obj.get("stream") != name or obj.get("observed") != observed:
            raise ValueError(f"Measurement stream or observation time differs for {name} key {key}")
        checked.add(identity)
    return len(checked)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path, help="Version CSV with " + ",".join(HISTORY))
    parser.add_argument("schedule", type=Path, help="Issue CSV with " + ",".join(SCHEDULE))
    parser.add_argument("--max-age-seconds", type=int, required=True)
    parser.add_argument("--processing-seconds", type=int, default=0)
    parser.add_argument(
        "--verify-files",
        type=Path,
        metavar="DIRECTORY",
        help="Verify the selected local wood or perimeter files before writing or auditing",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path, help="Write a new input manifest")
    action.add_argument("--check", type=Path, help="Audit an input log with " + ",".join(SELECTION))
    args = parser.parse_args(argv)
    try:
        rows = pin(args.history, args.schedule, max_age=args.max_age_seconds, processing=args.processing_seconds)
        if args.verify_files is not None:
            n = verify_files(rows, args.verify_files)
            print(f"Verified {n} selected local editions.")
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="") as sink:
                writer = csv.writer(sink, lineterminator="\n")
                writer.writerow(PIN)
                writer.writerows(rows)
        else:
            errors = audit(rows, args.check)
            if any(errors.values()):
                parser.error("Observation log differs. " + ", ".join(f"{k}={v}" for k, v in errors.items()))
    except (ValueError, OSError, OverflowError, csv.Error) as error:
        parser.error(str(error))
    print(f"{len(rows)} scheduled inputs, {sum(bool(r[2]) for r in rows)} with an eligible version.")


if __name__ == "__main__":
    main()
