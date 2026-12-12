#!/usr/bin/env python3
"""Fit the station-day occurrence model, calibrate on past years, and evaluate the subsequent year."""

import argparse
import csv
import hashlib
import io
import json
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix, hstack
from scipy.special import expit
from threadpoolctl import threadpool_limits
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

REPO = Path(__file__).resolve().parents[1]
HERE = REPO / "data" / "occurrence"
FEATURES = ["risk_score", "vpd_kpa", "wind_ms", "rain_7d_mm"]
REPLICATES = 300
PACIFIC = ZoneInfo("America/Los_Angeles")
IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/daily.py"
META = "https://mesonet.agron.iastate.edu/geojson/network/CA_ASOS.geojson"
NIFC = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0/query"
)
FILTER = (
    "POOState = 'US-CA' AND IncidentTypeCategory = 'WF' AND IsValid=1 AND IsQuarantined=0 "
    "AND FireDiscoveryDateTime >= TIMESTAMP '2021-01-01 08:00:00' "
    "AND FireDiscoveryDateTime < TIMESTAMP '2026-12-01 08:00:00'"
)


def download(directory, year):
    """Snapshot the ASOS fields used and the geographically assigned WFIGS counts."""
    where = FILTER.replace("2026-12-01", f"{year}-12-01")
    source = {
        "holdout_year": year,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "daily": IEM,
        "network": META,
        "incidents": NIFC,
        "where": where,
    }
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        listed = json.loads((REPO / "data/california_weather_stations.json").read_text())["weather_stations"]
        ids = sorted(st["station_id"].removeprefix("K") for st in listed)
        catalog = client.get(META).raise_for_status().json()["features"]
        station = (
            pd.DataFrame(
                [
                    (
                        f["id"],
                        f["properties"]["sname"],
                        *f["geometry"]["coordinates"],
                        f["properties"]["elevation"],
                    )
                    for f in catalog
                    if f["id"] in ids
                ],
                columns=["station", "name", "lon", "lat", "elev_m"],
            )
            .sort_values("station")
            .reset_index(drop=True)
        )
        if station.station.tolist() != ids:
            raise ValueError("IEM station inventory is incomplete")
        station.to_csv(directory / "stations.csv", index=False)
        # Use a keyset scan over the complete state before applying a distance rule.
        count = (
            client.get(NIFC, params={"f": "json", "where": where, "returnCountOnly": "true"})
            .raise_for_status()
            .json()["count"]
        )
        rows = []
        cursor = -1
        while len(rows) < count:
            r = (
                client.get(
                    NIFC,
                    params={
                        "f": "json",
                        "where": f"{where} AND OBJECTID>{cursor}",
                        "resultRecordCount": 2000,
                        "outFields": "OBJECTID,IrwinID,FireDiscoveryDateTime,InitialLatitude,InitialLongitude",
                        "outSR": 4326,
                        "returnGeometry": "true",
                        "orderByFields": "OBJECTID ASC",
                    },
                )
                .raise_for_status()
                .json()
            )
            if not r.get("features"):
                raise RuntimeError(f"Failed at OBJECTID {cursor}: {str(r)[:250]}")
            for f in r["features"]:
                a, geom = f["attributes"], f.get("geometry") or {}
                if a["OBJECTID"] <= cursor:
                    raise ValueError("Non-increasing WFIGS record key")
                cursor = a["OBJECTID"]
                lat, lon = a.get("InitialLatitude"), a.get("InitialLongitude")
                if not lat or not lon:
                    lat, lon = geom.get("y"), geom.get("x")
                rows.append((a["IrwinID"] or cursor, a["FireDiscoveryDateTime"], lat, lon))
            if len(rows) % 10000 == 0:
                print(f"WFIGS: {len(rows):,} / {count:,}", flush=True)
        if len(rows) != count:
            raise RuntimeError("WFIGS changed during fetch. Rerun --refresh.")
        source["all_records"] = len(rows)
        fires = pd.DataFrame(rows, columns=["id", "discovered", "lat", "lon"]).drop_duplicates("id")
        source["unique_ids"] = len(fires)
        fires = fires[fires.lat.between(32, 43) & fires.lon.between(-126, -113)].copy()
        source["usable_positions"] = len(fires)
        fires["day"] = pd.to_datetime(fires.discovered, unit="ms", utc=True).dt.tz_convert(PACIFIC).dt.date
        lat, lon = np.deg2rad(fires[["lat", "lon"]].to_numpy()).T
        y, x = np.deg2rad(station[["lat", "lon"]].to_numpy()).T
        h = np.sin((lat[:, None] - y) / 2) ** 2 + np.cos(lat[:, None]) * np.cos(y) * np.sin((lon[:, None] - x) / 2) ** 2
        km = 2 * 6371.0088 * np.arcsin(np.sqrt(h))
        fires["station"] = station.station.to_numpy()[km.argmin(axis=1)]
        fires["km"] = km.min(axis=1)
        # Assign once to the nearest station among all 14, including sites with missing weather.
        day = fires.loc[fires.km <= 40].groupby(["station", "day"]).size().rename("reports").reset_index()
        source["reports_within_40km"] = int(day.reports.sum())
        day.to_csv(directory / "daily_discoveries.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
        for attempt in range(4):
            response = client.get(
                IEM,
                params={
                    "stations": ",".join(ids),
                    "network": "CA_ASOS",
                    "format": "csv",
                    "year1": 2020,
                    "month1": 7,
                    "day1": 1,
                    "year2": year,
                    "month2": 11,
                    "day2": 30,
                },
            )
            if response.status_code != 429:
                break
            time.sleep(max(30, int(response.headers.get("Retry-After", "0"))))
        data = csv.DictReader(io.StringIO(response.raise_for_status().text))
        columns = ["station", "day", "max_temp_f", "min_rh", "max_wind_speed_kts", "precip_in"]
        weather = pd.DataFrame(data)[columns].sort_values(["station", "day"])
        if weather.duplicated(["station", "day"]).any():
            raise ValueError("Duplicate ASOS station-day")
        weather.to_csv(directory / "daily_observations.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
        print(f"Weather: {len(weather):,} station-days", flush=True)
        return source


def generate_scores(directory):
    sys.path.insert(0, str(REPO))
    from src.climate.models import AtmosphericConditions, GeographicPoint
    from src.fire_risk.fire_indices import evaluate_fire_weather_indices
    from src.fire_risk.fire_risk_engine import FireRiskEngine

    engine = FireRiskEngine()
    engine.logger.log_fire_risk_assessment = lambda *_: None
    raw = pd.read_csv(directory / "daily_observations.csv.gz", na_values=["None", "M"])
    raw["day"] = pd.to_datetime(raw.day)
    weather = raw.set_index(["station", "day"]).sort_index()
    scores = []
    for site in pd.read_csv(directory / "stations.csv").itertuples(index=False):
        point = GeographicPoint(site.lat, site.lon, site.elev_m)
        series = weather.loc[site.station].asfreq("D")
        previous = None
        dry_days = run = 0
        print("Scoring", site.station, flush=True)
        for ts, high, rh, wind, rain in series.itertuples():
            if not (-40 <= high <= 145 and 0 <= rh <= 100 and 0 <= wind <= 150 and 0 <= rain <= 25):
                run = dry_days = 0
                previous = None
                continue
            rain *= 25.4
            dry_days = 0 if rain >= 0.5 else dry_days + 1
            # Consistent with the daily fire-weather outlook: daily high, minimum RH,
            # highest non-gust wind, total rain. No day-D observations are used.
            cond = AtmosphericConditions(
                temperature=(high - 32) * 5 / 9,
                humidity=rh,
                pressure=1013.25,
                wind_speed=wind * 1852 / 3600,
                wind_direction=0,
                precipitation=rain / 24,
                cloud_cover=0,
                visibility=16,
                uv_index=0,
            )
            previous = evaluate_fire_weather_indices(
                cond, month=ts.month, days_since_rain=dry_days, previous=previous, rain_24h_mm=rain
            )
            run += 1
            if run < 11 or ts.date() < date(2020, 12, 30):
                continue
            result = engine.assess_fire_risk(
                point,
                cond,
                days_since_rain=dry_days,
                assessment_time=ts.to_pydatetime(),
                fire_indices=previous,
            )
            scores.append((site.station, ts, result.risk_score, previous.fwi, cond.temperature))
    return pd.DataFrame(scores, columns=["station", "weather_day", "risk", "fwi", "temp_c"])


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_data(directory):
    source = json.loads((directory / "source_snapshot.json").read_text())
    for name in ("daily_observations.csv.gz", "daily_discoveries.csv.gz", "daily_scores.csv.gz", "stations.csv"):
        if sha256(directory / name) != source["sha256"][name]:
            raise ValueError(f"Source snapshot checksum mismatch for {name}")
    year = source["holdout_year"]
    obs = pd.read_csv(directory / "daily_observations.csv.gz", parse_dates=["day"], na_values=["None", "M"])
    obs = obs.sort_values(["station", "day"])
    # Ensure seven observations span seven consecutive calendar days.
    obs["rain_7d_mm"] = obs.groupby("station").precip_in.transform(lambda x: x.rolling(7).sum()) * 25.4
    days = obs.day.to_numpy(dtype="datetime64[D]")
    first = obs.groupby("station").day.shift(6).to_numpy(dtype="datetime64[D]")
    obs.loc[days - first != np.timedelta64(6, "D"), "rain_7d_mm"] = np.nan
    obs["wind_ms"] = obs.max_wind_speed_kts * 1852 / 3600
    scores = pd.read_csv(directory / "daily_scores.csv.gz", parse_dates=["weather_day"])
    df = scores.merge(
        obs.rename(columns={"day": "weather_day"}), how="left", on=["station", "weather_day"], validate="one_to_one"
    )
    t = df.temp_c
    df["vpd_kpa"] = 0.6108 * np.exp(17.27 * t / (t + 237.3)) * (1 - df.min_rh / 100)
    df["risk_score"] = df.risk
    df["day"] = pd.to_datetime(df.weather_day.to_numpy(dtype="datetime64[D]") + np.timedelta64(2, "D"))
    df["year"] = df.day.dt.year
    df["month"] = df.day.dt.month
    df = df[df.year.between(2021, year) & (df.month <= 11)]
    if not np.isfinite(df[FEATURES].to_numpy()).all():
        raise ValueError("Scores require complete weather windows")
    fires = pd.read_csv(directory / "daily_discoveries.csv.gz", parse_dates=["day"])
    if fires.reports.sum() != source["reports_within_40km"] or (fires.reports <= 0).any():
        raise ValueError("Incomplete discovery counts")
    # Assignment to the nearest of all stations precedes exclusion for weather gaps.
    df = df.merge(fires, how="left", on=["station", "day"], validate="one_to_one")
    df["reports"] = df.reports.fillna(0).astype(int)
    df["event"] = (df.reports > 0).astype(int)
    df["station_id"] = "K" + df.station
    df["group"] = df.station_id + "_" + df.month.astype(str)
    train = df[df.year < year].copy()
    test = df[df.year == year].copy()
    if train.day.max() >= test.weather_day.min() or test.day.nunique() != date(year, 11, 30).timetuple().tm_yday:
        raise ValueError("Incomplete or overlapping temporal partitions")
    return train, test


def design(train, target):
    """Learn category inventory and scaling exclusively on the earlier rows."""
    groups = sorted(train.group.unique())
    if not set(target.group) <= set(groups):
        raise ValueError("Unseen station and month")
    stats = train[FEATURES]
    mean, scale = stats.mean(), stats.std()

    def encode(rows):
        fixed = pd.get_dummies(rows.group).reindex(columns=groups, fill_value=False)
        z = (rows[FEATURES] - mean) / scale
        return hstack([csr_matrix(fixed.to_numpy(dtype=float)), z.to_numpy()], format="csr")

    return encode(train), encode(target), groups, mean.to_dict(), scale.to_dict()


def fit(x, y, weights=None):
    return LogisticRegression(max_iter=500, tol=1e-8, solver="lbfgs").fit(x, y, sample_weight=weights)


def calibration_data(train):
    """Predict each calibration year using years strictly before it."""
    heldout = train.year.to_numpy() >= 2023
    logits = np.full(len(train), np.nan)
    for year in sorted(train.year[heldout].unique()):
        earlier = train[train.year < year]
        mask = train.year == year
        x, val, *_ = design(earlier, train[mask])
        logits[mask] = fit(x, earlier.event).decision_function(val)
    return logits[heldout, None], heldout


def select_calibration(logits, labels, years):
    """Use a second sigmoid only when it lowers forward Brier loss on historical folds."""
    direct, adjusted, observed = [], [], []
    for year in sorted(set(years))[1:]:
        earlier, mask = years < year, years == year
        candidate = fit(logits[earlier], labels[earlier])
        direct.extend(expit(logits[mask, 0]))
        adjusted.extend(candidate.predict_proba(logits[mask])[:, 1])
        observed.extend(labels[mask])
    if not observed:
        raise ValueError("Need at least two calibration years before the holdout")
    before = float(brier_score_loss(observed, direct))
    after = float(brier_score_loss(observed, adjusted))
    platt = fit(logits, labels)
    return {
        "method": "station_month_logistic",
        "validation_n": len(observed),
        "direct_brier": before,
        "platt_brier": after,
        "apply_platt": after < before and bool(platt.coef_[0, 0] > 0),
        "platt_intercept": platt.intercept_[0],
        "platt_slope": platt.coef_[0, 0],
    }


def train_model(train):
    x, _, groups, mean, scale = design(train, train)
    y = train.event.to_numpy()
    calibrate, mask = calibration_data(train)
    check = select_calibration(calibrate, y[mask], train.year.to_numpy()[mask])
    n = len(groups)

    def calibrated(weights):
        base = fit(x, y, weights)
        a, b = 0.0, 1.0
        if check["apply_platt"]:
            platt = fit(calibrate, y[mask], weights[mask])
            a, b = platt.intercept_[0], platt.coef_[0, 0]
        # Fold the intercept into each group for compact scoring.
        params = b * base.coef_[0]
        params[:n] += a + b * base.intercept_[0]
        return params, a, b

    params, a, b = calibrated(np.ones(len(train)))
    seasonal = fit(x[:, :n], y)
    baseline = seasonal.coef_[0] + seasonal.intercept_[0]
    # Paired two-week blocks across sites. Stratify by year to retain annual coverage.
    # Fix the earlier out-of-fold logits and feature scaling, refit the selected model.
    rng = np.random.default_rng(2501)
    draws = np.empty((REPLICATES, len(params)))
    year_blocks = []
    for _, rows in train.groupby("year"):
        idx = np.flatnonzero(train.year.to_numpy() == rows.year.iloc[0])
        blocks = (rows.day.dt.dayofyear.to_numpy() - 1) // 14
        year_blocks.append((idx, blocks, int(blocks.max() + 1)))
    for i in range(REPLICATES):
        weights = np.empty(len(train))
        for idx, blocks, k in year_blocks:
            weights[idx] = rng.multinomial(k, np.ones(k) / k)[blocks]
        draws[i] = calibrated(weights)[0]
    # At inference only one station-month intercept can be active at a time.
    cov = np.cov(draws, rowvar=False)
    return {
        "model_version": "2.5.0",
        "training_start": str(train.day.min().date()),
        "training_end": str(train.day.max().date()),
        "training_days": len(train),
        "training_events": int(y.sum()),
        "calibration": {
            **check,
            "start": "2023-01-01",
            "end": str(train.day.max().date()),
            "n": int(mask.sum()),
            "intercept": a,
            "slope": b,
        },
        "bootstrap_replicates": REPLICATES,
        "features": FEATURES,
        "mean": mean,
        "scale": scale,
        "limits": {f: [train[f].min(), train[f].max()] for f in FEATURES},
        "coefficients": params[n:].tolist(),
        "covariance": cov[n:, n:].tolist(),
        "groups": {
            key: {
                "intercept": params[i],
                "baseline": baseline[i],
                "variance": cov[i, i],
                "covariance": cov[i, n:].tolist(),
            }
            for i, key in enumerate(groups)
        },
    }


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def matched_auc(frame, key):
    """Concordance over same-station, same-month event/non-event pairs."""
    favorable = pairs = 0
    for _, batch in frame.groupby("group"):
        diff = batch.loc[batch.event == 1, key].to_numpy()[:, None] - batch.loc[batch.event == 0, key].to_numpy()
        favorable += (diff > 0).sum() + (diff == 0).sum() / 2
        pairs += diff.size
    return float(favorable / pairs)


def summarize(frame, key):
    y = frame.event.to_numpy()
    p = frame[key].to_numpy()
    # Common block draws across models permit paired comparisons.
    blocks = (frame.day.dt.dayofyear.to_numpy() - 1) // 14
    k = int(blocks.max() + 1)
    draws = np.random.default_rng(2401).multinomial(k, np.ones(k) / k, size=2000)
    ranks = np.unique(p, return_inverse=True)[1]

    def weighted_auc(w):
        positive = np.bincount(ranks, weights=w * y)
        negative = np.bincount(ranks, weights=w * (1 - y))
        return np.sum(positive * (negative.cumsum() - negative * 0.5)) / (positive.sum() * negative.sum())

    aucs = np.array([weighted_auc(draw[blocks]) for draw in draws])
    low, high = np.quantile(aucs, [0.025, 0.975])
    bins = []
    for i in range(10):
        mask = np.minimum((10 * p).astype(int), 9) == i
        if mask.any():
            bins.append(
                {
                    "lower": i / 10,
                    "upper": (i + 1) / 10,
                    "n": int(mask.sum()),
                    "predicted": p[mask].mean(),
                    "observed": y[mask].mean(),
                }
            )
    picks = frame.sort_values(["day", key, "station_id"], ascending=[True, False, True]).groupby("day").head(2)
    return {
        "n": len(frame),
        "event_days": int(y.sum()),
        "negative_days": int((1 - y).sum()),
        "auc": float(roc_auc_score(y, p)),
        "auc_low": low,
        "auc_high": high,
        "matched_auc": matched_auc(frame, key),
        "average_precision": float(average_precision_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
        "mean_prediction": p.mean(),
        "observed": y.mean(),
        "ece": sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in bins) / len(y),
        "reliability": bins,
        "hits_top2": int(picks.event.sum()),
        "selections": len(picks),
    }, aucs


def evaluate(directory, model, holdout):
    sys.path.insert(0, str(REPO))
    from src.fire_risk.occurrence import predict_occurrence

    # Run the same pure function as the API, using only day D−2 features.
    valid = np.ones(len(holdout), dtype=bool)
    for f, (lo, hi) in model["limits"].items():
        valid &= holdout[f].between(lo, hi).to_numpy()
    excluded = int((~valid).sum())
    holdout = holdout[valid]
    predictions = []
    for row in holdout.itertuples(index=False):
        item = predict_occurrence(
            row.station_id,
            row.day.date(),
            row.weather_day.date(),
            model=model,
            **{f: getattr(row, f) for f in FEATURES},
        )
        predictions.append((item["probability"], item["baseline_probability"]))
    test = holdout.copy()
    test["prediction"], test["baseline"] = zip(*predictions)
    metrics, new = summarize(test, "prediction")
    baseline, old = summarize(test, "baseline")
    delta_lo, delta_hi = np.quantile(new - old, [0.025, 0.975])
    # Keep the pre-calibration result for an honest assessment of reliability drift.
    cal = model["calibration"]
    p = test.prediction.to_numpy()
    raw = expit((np.log(p / (1 - p)) - cal["intercept"]) / cal["slope"])
    alternate = expit(cal["platt_intercept"] + cal["platt_slope"] * np.log(raw / (1 - raw)))
    columns = ["station_id", "day", "weather_day", *FEATURES, "temp_c", "min_rh", "reports"]
    test[columns].to_csv(directory / "holdout.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
    info = {
        "holdout_start": str(test.day.min().date()),
        "holdout_end": str(test.day.max().date()),
        "metrics": metrics,
        "baseline": baseline,
        "delta_auc": metrics["auc"] - baseline["auc"],
        "delta_low": delta_lo,
        "delta_high": delta_hi,
        "outside_training_range": excluded,
        "platt": {"brier": float(brier_score_loss(test.event, alternate)), "mean_prediction": alternate.mean()},
        "direct_logistic": {"brier": float(brier_score_loss(test.event, raw)), "mean_prediction": raw.mean()},
        "sha256": {name: sha256(directory / name) for name in ("model.json", "holdout.csv.gz", "stations.csv")},
    }
    save(directory / "evaluation.json", info)
    print(
        f"Holdout n={len(test)}, AUC={metrics['auc']:.6f} vs baseline {baseline['auc']:.6f}, "
        f"Brier={metrics['brier']:.6f}, ECE={metrics['ece']:.6f}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE, help="Snapshot and output folder")
    parser.add_argument(
        "--refresh", action="store_true", help="Download updated WFIGS and IEM data into an empty folder"
    )
    parser.add_argument("--holdout-year", type=int, help="Final complete Jan–Nov for --refresh (default 2026)")
    parser.add_argument("--rescore", action="store_true", help="Recalculate daily scores with the local risk engine")
    args = parser.parse_args()
    directory = args.directory
    if args.holdout_year is not None and not args.refresh:
        parser.error("Use --holdout-year only with --refresh")
    if args.refresh:
        year = args.holdout_year or 2026
        if year < 2025 or date(year, 11, 30) >= datetime.now(PACIFIC).date():
            parser.error("Choose a completed January–November period in 2025 or later")
        directory.mkdir(parents=True, exist_ok=True)
        if any(directory.iterdir()):
            parser.error("Use --directory with an empty destination for a fresh snapshot")
        source = download(directory, year)
    elif args.rescore:
        source = json.loads((directory / "source_snapshot.json").read_text())
        for name, digest in source["sha256"].items():
            if name != "daily_scores.csv.gz" and sha256(directory / name) != digest:
                raise ValueError(f"Modified input {name}")
    if args.refresh or args.rescore:
        scores = generate_scores(directory)
        scores.to_csv(directory / "daily_scores.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
        source["score_source"] = "Local FireRiskEngine"
        source["sha256"] = {
            name: sha256(directory / name)
            for name in ("stations.csv", "daily_observations.csv.gz", "daily_discoveries.csv.gz", "daily_scores.csv.gz")
        }
        save(directory / "source_snapshot.json", source)
    train, holdout = read_data(directory)
    with threadpool_limits(limits=1):
        model = train_model(train)
        save(directory / "model.json", model)
        evaluate(directory, model, holdout)


if __name__ == "__main__":
    main()
