"""Export content-addressed measurements with explicit local availability intervals."""

import csv
import json

from scripts.pin_observations import HISTORY


def export_editions(output, versions):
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
