"""Write cumulative hourly model footprints to standard output as GeoJSON."""

import argparse
import json

from src.fire_risk.resolution_study import ARCHIVES, EVENTS, resolution_replay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", choices=EVENTS)
    parser.add_argument("--terrain", choices=("mapped", "analytical"), default="mapped")
    parser.add_argument("--cell-size", type=int, choices=tuple(ARCHIVES), default=40, help="Spacing in meters")
    args = parser.parse_args()
    result = resolution_replay(args.event, args.terrain, args.cell_size)
    if result["status"] == "unavailable":
        parser.error("Missing or unverified raster data for this replay.")
    print(json.dumps(result, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
