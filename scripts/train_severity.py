"""Refresh and fit the conditional large-fire model. Run from the repository root."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

ROOT = Path(__file__).resolve().parents[1] / "data/severity"
DATA = ROOT / "incidents.csv.gz"
URL = (
    "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/WFIGS_Incident_Locations/FeatureServer/0/query"
)
DISCOVERY_WHERE = (
    "POOState = 'US-CA' AND IncidentTypeCategory = 'WF' AND IsValid=1 AND IsQuarantined=0 "
    "AND FireDiscoveryDateTime >= TIMESTAMP '2021-01-01 08:00:00' "
    "AND FireDiscoveryDateTime < TIMESTAMP '2026-12-01 08:00:00' "
)
WHERE = DISCOVERY_WHERE + "AND FinalAcres>0 AND DiscoveryAcres>0 AND DiscoveryAcres<100"


def fetch_incidents(where: str, fields: str):
    """Read one WFIGS cohort in stable object ID order, checking for page gaps."""
    rows = []
    cursor = -1
    with httpx.Client(timeout=50) as client:
        n = (
            client.get(URL, params=dict(f="json", where=where, returnCountOnly="true"))
            .raise_for_status()
            .json()["count"]
        )
        while len(rows) < n:
            params = dict(
                f="json",
                where=f"{where} AND OBJECTID>{cursor}",
                orderByFields="OBJECTID ASC",
                outFields=fields,
                resultRecordCount=2000,
                returnGeometry="false",
            )
            res = client.get(URL, params=params).raise_for_status().json()
            if not res.get("features"):
                raise ValueError(str(res)[:250])
            for r in res["features"]:
                a = r["attributes"]
                if a["OBJECTID"] <= cursor:
                    raise RuntimeError("Incident archive returned an unordered page")
                cursor = a["OBJECTID"]
                rows.append(a)
    if len(rows) != n:
        raise RuntimeError("Incident archive changed during download")
    return rows


def download():
    fields = "OBJECTID,IrwinID,FireDiscoveryDateTime,DiscoveryAcres,FinalAcres,InitialLatitude,InitialLongitude"
    rows = [
        (
            a["IrwinID"] or a["OBJECTID"],
            a["FireDiscoveryDateTime"],
            a["DiscoveryAcres"],
            a["FinalAcres"],
            a["InitialLatitude"],
            a["InitialLongitude"],
        )
        for a in fetch_incidents(WHERE, fields)
    ]
    n = len(rows)
    df = pd.DataFrame(rows, columns=["id", "discovery", "initial", "final", "lat", "lon"]).drop_duplicates("id")
    df = df[df.lat.between(32, 43) & df.lon.between(-126, -113)].copy()
    stamp = pd.to_datetime(df.discovery, unit="ms", utc=True).dt.tz_convert("America/Los_Angeles")
    df["day"] = stamp.dt.date
    df["hour"] = stamp.dt.hour
    df["large"] = (df.final >= 100).astype(int)
    df["lat"] = df.lat.round(2)
    df["lon"] = df.lon.round(2)
    df[["day", "hour", "lat", "lon", "initial", "large"]].sort_values(["day", "hour", "lat", "lon"]).to_csv(
        DATA, index=False, compression={"method": "gzip", "mtime": 0}
    )
    (ROOT / "source.json").write_text(
        json.dumps(
            dict(
                endpoint=URL,
                where=WHERE,
                records=n,
                included=len(df),
                retrieved=pd.Timestamp.now(tz="UTC").isoformat(),
                sha256=hashlib.sha256(DATA.read_bytes()).hexdigest(),
            ),
            indent=2,
        )
        + "\n"
    )
    print(df.groupby(stamp.dt.year).large.agg(["count", "sum", "mean"]))
    print(df.groupby("large").initial.describe())


def train():
    from src.fire_risk.severity import features

    assert hashlib.sha256(DATA.read_bytes()).hexdigest() == json.loads((ROOT / "source.json").read_text())["sha256"]
    df = pd.read_csv(DATA, parse_dates=["day"])
    # Only two 2021 incidents have both sizes. Leave a month between the training and test cohorts.
    tr = df.day.between("2022-01-01", "2025-11-30").to_numpy()
    te = (df.day.dt.year == 2026).to_numpy()
    assert df[tr].day.max() < df[te].day.min()
    x = np.asarray([features(r.lat, r.lon, r.day.month, r.hour) for r in df.itertuples()])
    y = df.large.to_numpy()

    def fit(w):
        return LogisticRegression(tol=1e-9, max_iter=400).fit(x[tr], y[tr], sample_weight=w)

    def coef(est):
        return np.r_[est.intercept_, est.coef_[0]].round(10).tolist()

    est = fit(None)
    scores = est.predict_proba(x[te])[:, 1]
    # Resample concurrent calendar months to preserve clusters of incident reports.
    ids = pd.factorize(df.loc[tr, "day"].dt.to_period("M"))[0]
    rng = np.random.default_rng(27)
    n = int(ids.max() + 1)
    draws = [coef(fit(row[ids])) for row in rng.multinomial(n, np.full(n, 1 / n), size=200)]
    density = df.loc[tr, ["lat", "lon"]].round(1).value_counts().sort_index()
    stats = dict(
        training_n=int(tr.sum()),
        training_events=int(y[tr].sum()),
        test_n=int(te.sum()),
        test_events=int(y[te].sum()),
        threshold_acres=100,
        auc=roc_auc_score(y[te], scores),
        average_precision=average_precision_score(y[te], scores),
        brier=brier_score_loss(y[te], scores),
        baseline_brier=brier_score_loss(y[te], np.full(te.sum(), y[tr].mean())),
        mean_prediction=scores.mean(),
        observed=y[te].mean(),
        scope="California WFIGS reports below 100 acres at discovery with a recorded positive final size. Outcome is at least 100 final acres. Reporting is selective.",
        interval="95% model uncertainty from training-month resampling. Excludes reporting bias.",
        train_start="2022-01-01",
        train_end="2025-11-30",
        test_start="2026-01-01",
        test_end="2026-11-30",
    )
    result = dict(
        summary=stats,
        coef=coef(est),
        bootstrap=draws,
        density=[[lat, lon, int(count)] for (lat, lon), count in density.items()],
    )
    (ROOT / "model.json").write_text(json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n")
    print(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    if parser.parse_args().refresh:
        download()
    train()
