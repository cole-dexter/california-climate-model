"""Acquire 40 m USGS and LANDFIRE samples for a fixed-extent replay sensitivity study."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import sleep

import httpx
import numpy as np

from src.climate.replays import HISTORICAL_EVENTS
from src.data_ingestion.landscape import _DEM, _LANDFIRE, _bbox, _bounds, _classify_fuels, _export, _samples
from src.fire_risk.resolution_study import ARCHIVES, EVENTS, MANIFEST, WIDTH_M
from src.utils.config import config

FINE, COARSE = min(ARCHIVES), max(ARCHIVES)
N = WIDTH_M // FINE
SOURCES = {"DEM": _DEM, "FBFM40": _LANDFIRE.format(year=2016, product="FBFM40")}


def download(job):
    event_id, product = job
    event = HISTORICAL_EVENTS[event_id]
    bounds = _bounds(event["latitude"], event["longitude"], FINE, N)
    for attempt in range(3):
        try:
            band = _export(SOURCES[product], bounds, N, product == "DEM")
            break
        except (httpx.HTTPError, ValueError):
            if attempt == 2:
                raise
            sleep(2**attempt)
    if not np.isfinite(band).all():
        raise ValueError(f"Missing {product} cells for {event_id}")
    if product == "DEM":
        if band.min() < -150 or band.max() > 5000:
            raise ValueError(f"Invalid elevations for {event_id}")
    elif not _classify_fuels(band).all():
        raise ValueError(f"Unknown fuel class for {event_id}")
    print(event_id, product, band.shape, "center", band[N // 2, N // 2], flush=True)
    return f"{product}_2016_{N}_{_bbox(bounds)}", band.astype("<f4" if product == "DEM" else "<i2")


def build(output: Path):
    config.live_data_timeout_seconds = 60
    jobs = [(event_id, product) for event_id in EVENTS for product in SOURCES]
    with ThreadPoolExecutor(max_workers=3) as pool:
        fine = dict(pool.map(download, jobs))
    # The dashboard archive already supplies the 120 m rasters at the very same bounds.
    coarse = _samples(output)
    coarse_keys = (key.replace(f"_{N}_", f"_{WIDTH_M // COARSE}_") for key in fine)
    bands = {key: coarse[key] for key in coarse_keys}
    bands.update(fine)
    metadata = {
        "fine_retrieved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": SOURCES,
        "coarse_archive": ARCHIVES[COARSE],
        "fine_archive": ARCHIVES[FINE],
        "crs": "EPSG:4326",
        "array_sha256": {key: sha256(values.tobytes()).hexdigest() for key, values in bands.items()},
    }
    np.savez_compressed(output / ARCHIVES[FINE], **fine)
    (output / MANIFEST).write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1] / "data")
