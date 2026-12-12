"""Build the small offline California climate archive. See docs/history.md."""

import argparse
import json
import math
import time
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
from urllib.parse import urlencode
from urllib.request import urlopen

import shapefile
import shapely
from shapely.geometry import shape


DIV = "https://www.ncei.noaa.gov/pub/data/cirs/climdiv/"
COUNTIES = "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_county_500k.zip"
ERA5 = "https://archive-api.open-meteo.com/v1/archive"
FIRST = 1991
VPD = "vapour_pressure_deficit_max"
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "county_history.json"


def fetch(url: str, path: Path) -> Path:
    """Resume a build without re-requesting previously cached files."""
    if not path.exists():
        print(f"Downloading {path.name}", flush=True)
        with urlopen(url, timeout=90) as response:
            content = response.read()
        if url.startswith(ERA5):
            json.loads(content)["daily"]
        path.write_bytes(content)
        if url.startswith(ERA5):
            time.sleep(10)  # A long time series is billed as many requests.
    return path


def county_geometry(archive):
    counties = {}
    with shapefile.Reader(str(archive)) as source:
        for item in source.iterShapeRecords():
            if item.record.STATEFP == "06":
                counties[item.record.GEOID] = (item.record.NAME, shape(item.shape))
    if len(counties) != 58:
        raise ValueError("Incomplete county geography")
    # Simplify adjacent counties together so the outlines share the same edges.
    simple = shapely.coverage_simplify([c[1] for c in counties.values()], 0.018)
    for (fips, (name, original)), geo in zip(counties.items(), simple):
        land = max(shapely.get_parts(original), key=lambda p: p.area)
        center = land.centroid
        if not land.contains(center):
            center = land.representative_point()
        rings = [[[round(x, 4), round(y, 4)] for x, y in polygon.exterior.coords] for polygon in shapely.get_parts(geo)]
        yield fips, name, (round(center.y, 4), round(center.x, 4)), rings


def annual_county_data(path, is_temp, last_year):
    values = {}
    with path.open() as rows:
        for line in rows:
            if not line.startswith("04"):  # NOAA's state number for California
                continue
            year = int(line[7:11])
            if not FIRST <= year <= last_year:
                continue
            months = [float(v) for v in line[11:].split()]
            if len(months) != 12 or min(months) <= -90 or not all(map(math.isfinite, months)):
                raise ValueError(f"Missing monthly value in {path} row {line[:11]}")
            value = (mean(months) - 32) / 1.8 if is_temp else sum(months) * 25.4
            values["06" + line[2:5], year] = round(value, 2)
    return values


def dry_days(cache_dir, point, last_year):
    """Count days reaching 3 kPa daily maximum VPD at one ERA5 reference cell."""
    lat, lon = point
    start, end = date(FIRST, 1, 1), date(last_year, 12, 31)
    params = dict(
        latitude=lat,
        longitude=lon,
        start_date=start,
        end_date=end,
        daily=VPD,
        models="era5",
        timezone="America/Los_Angeles",
    )
    cache = cache_dir / f"era5-{lat}-{lon}-{FIRST}-{last_year}.json"
    obj = json.loads(fetch(f"{ERA5}?{urlencode(params)}", cache).read_bytes())
    daily = obj["daily"]
    days = (end - start).days + 1
    if obj["daily_units"][VPD] != "kPa" or len(daily[VPD]) != days or len(daily["time"]) != days:
        raise ValueError(f"Invalid series for {point}")
    counts = dict.fromkeys(range(FIRST, last_year + 1), 0)
    for i, (stamp, value) in enumerate(zip(daily["time"], daily[VPD])):
        day = start + timedelta(days=i)
        if stamp != day.isoformat() or value is None or not math.isfinite(value):
            raise ValueError(f"Gap in {cache} at {day}")
        counts[day.year] += int(value >= 3)
    return [obj["latitude"], obj["longitude"]], counts


def build(cache, version, last_year, individual_sites):
    cache.mkdir(exist_ok=True, parents=True)
    geometry = sorted(county_geometry(fetch(COUNTIES, cache / "cb_2024_us_county_500k.zip")))
    fields = {}
    for field in ("tmpccy", "pcpncy"):
        filename = f"climdiv-{field}-v1.0.0-{version}"
        fields[field] = annual_county_data(fetch(DIV + filename, cache / filename), field == "tmpccy", last_year)
    region_file = fetch(DIV + "county-to-climdivs.txt", cache / "county-to-climdivs.txt")
    divisions = {row.split()[0]: row.split()[2] for row in region_file.read_text().splitlines() if row.startswith("06")}
    # The bundled snapshot has ERA5 observations for 49 centroid queries.
    # Keep its sampling frame reproducible even if the raw cache changes.
    shared = {"06069", "06081", "06085", "06091", "06097", "06099", "06111", "06113", "06115"}
    sites = {f: point for f, _, point, _ in geometry if individual_sites or f not in shared}
    result = []
    for fips, name, (lat, lon), rings in geometry:
        region = divisions[fips]
        distance, reference = min(
            (111 * math.hypot(lat - y, 0.8 * (lon - x)), site)
            for site, (y, x) in sites.items()
            if divisions[site] == region
        )
        cell, counts = dry_days(cache, sites[reference], last_year)
        annual = [
            [fields["tmpccy"][fips, year], fields["pcpncy"][fips, year], counts[year]]
            for year in range(FIRST, last_year + 1)
        ]
        result.append(
            dict(
                fips=fips,
                name=name,
                rings=rings,
                reference=reference,
                reference_distance_km=round(distance, 1),
                climate_division=region,
                era5_cell=cell,
                annual=annual,
            )
        )
    return dict(
        noaa_version=version, first_year=FIRST, last_year=last_year, reference_count=len(sites), counties=result
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--version", default="20261207", help="NOAA processing date (YYYYMMDD)")
    parser.add_argument("--through", type=int, default=2025)
    parser.add_argument("--individual-sites", action="store_true", help="Request VPD at every county center")
    options = parser.parse_args()
    if not 2020 <= options.through < date.today().year:
        parser.error("Choose a completed year from 2020 onward")
    payload = build(options.cache, options.version, options.through, options.individual_sites)
    OUTPUT.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n")
