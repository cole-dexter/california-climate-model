"""Save the current public station and satellite feeds as an offline observation sample."""

import json
import time
from datetime import datetime

import httpx

from src.data_ingestion import environment as env
from src.data_ingestion import field_observations as field


def main():
    # Sample every fifth station plus extra coverage near four study points.
    locations = json.loads((field.config.data_dir / "field_observations/stations.json").read_text())
    ids = set(list(locations)[::5])
    for y, x in [(34.14, -118.8), (39.2, -120.2), (39.8, -121.43), (37.89, -119.25)]:
        ids.update(
            sorted(locations, key=lambda k: (locations[k]["lat"] - y) ** 2 + ((locations[k]["lon"] - x) * 0.8) ** 2)[
                :10
            ]
        )
    reports = []
    for site in sorted(ids):
        try:
            reports.append(env._raws_site(site, int(time.time()) // 300))
        except (ValueError, KeyError, TypeError, httpx.HTTPError):
            print(f"No observation for {site}")
        time.sleep(0.25)
    feeds = {key: group.copy() for key, group in field._live(datetime.now(field.UTC), 34.14, -118.8, 75).items()}
    feeds["raws"] = {"rows": field._raws(reports), "retrieved_at": datetime.now(field.UTC).isoformat()}
    cutoff = datetime.now(field.UTC)
    missing = set(field.SOURCES) - set(feeds)
    if missing:
        raise SystemExit(f"Could not refresh {sorted(missing)}. Existing archive preserved.")
    for code, group in feeds.items():
        # This radius contains the complete California search region, including border pixels.
        selected, _ = field._select(group, code, 37, -119, 1500, cutoff)
        if code not in field.SATELLITES and not selected:
            raise SystemExit(f"No timely observations for {code}. Existing archive preserved.")
        group["rows"] = [
            {k: v for k, v in row.items() if k not in ("distance_km", "age_minutes", "source")} for row in selected
        ]
        group["url"] = field.SOURCES[code][1]
        print(code, len(selected))
    feeds["snotel"]["metadata_url"] = str(httpx.URL(field.STATIONS, params=field.SITE_PARAMS))
    doc = dict(as_of=cutoff.isoformat(), feeds={key: feeds[key] for key in field.SOURCES})
    out = field.config.data_dir / field.ARCHIVE
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, allow_nan=False, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out)


if __name__ == "__main__":
    main()
