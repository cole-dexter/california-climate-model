"""Fit the opt-in discovery-size model on California WFIGS reports marked out."""

from __future__ import annotations

import argparse
import hashlib
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from scripts.train_severity import DISCOVERY_WHERE, ROOT, URL, fetch_incidents
from src.fire_risk.severity import features, size_feature

WHERE = (
    DISCOVERY_WHERE + "AND DiscoveryAcres>0 AND DiscoveryAcres<100 AND FireOutDateTime IS NOT NULL AND IncidentSize>0"
)
FIELDS = (
    "OBJECTID,IrwinID,FireDiscoveryDateTime,FireOutDateTime,CreatedOnDateTime_dt,ModifiedOnDateTime_dt,"
    "DiscoveryAcres,IncidentSize,FinalAcres,InitialLatitude,InitialLongitude"
)
DATA = ROOT / "discovery_incidents.csv.gz"
SOURCE = ROOT / "discovery_source.json"
MODEL = ROOT / "discovery_model.json"


def freeze(rows, retrieved):
    """Keep the report's last modification date to embargo later revisions during fitting."""
    d = pd.DataFrame(rows)
    ids = d.IrwinID.fillna(d.OBJECTID)
    d = d[~ids.duplicated() & d.InitialLatitude.between(32, 43) & d.InitialLongitude.between(-126, -113)].copy()

    def local(column):
        return pd.to_datetime(d[column], unit="ms", utc=True).dt.tz_convert("America/Los_Angeles")

    discovery = local("FireDiscoveryDateTime")
    out = local("FireOutDateTime")
    created = local("CreatedOnDateTime_dt")
    modified = local("ModifiedOnDateTime_dt")
    valid = (discovery <= out) & (out <= modified) & (created <= modified) & (modified <= pd.Timestamp(retrieved))
    records = pd.DataFrame(
        {
            "day": discovery.dt.date,
            "hour": discovery.dt.hour,
            "lat": d.InitialLatitude.round(2),
            "lon": d.InitialLongitude.round(2),
            "initial": d.DiscoveryAcres,
            "out": out.dt.date,
            "modified": modified.dt.date,
            "large": (d.IncidentSize >= 100).astype(int),
            "large_final": (d.FinalAcres >= 100).astype("Int64").where(d.FinalAcres > 0),
        }
    )[valid]
    records.sort_values(["day", "hour", "lat", "lon", "initial"]).to_csv(
        DATA, index=False, compression={"method": "gzip", "mtime": 0}
    )
    source = dict(
        endpoint=URL,
        where=WHERE,
        fields=FIELDS,
        records=len(rows),
        included=len(records),
        retrieved=retrieved,
        sha256=hashlib.sha256(DATA.read_bytes()).hexdigest(),
    )
    SOURCE.write_text(json.dumps(source, indent=2) + "\n")


def split(d, year):
    """A record last edited after the training cutoff cannot enter that year's fit."""
    cutoff = f"{year - 1}-11-30"
    train = (d.day <= cutoff) & (d.out <= cutoff) & (d.modified <= cutoff)
    test = d.day.between(f"{year}-01-01", f"{year}-11-30")
    return train.to_numpy(), test.to_numpy()


def fit(x, y, weights=None):
    return LogisticRegression(max_iter=400, tol=1e-9).fit(x, y, sample_weight=weights)


def coefficients(estimator):
    return np.r_[estimator.intercept_, estimator.coef_[0]].round(10).tolist()


def metrics(y, p):
    return dict(
        brier=brier_score_loss(y, p),
        auc=roc_auc_score(y, p),
        average_precision=average_precision_score(y, p),
        mean_prediction=p.mean(),
        observed=y.mean(),
    )


def calibration(y, p):
    bins = [0, 0.01, 0.02, 0.05, 0.10, 1]
    rows = []
    for lo, hi in zip(bins, bins[1:]):
        mask = (lo <= p) & (p < hi)
        if mask.any():
            rows.append(
                dict(
                    lower=lo,
                    upper=hi,
                    n=int(mask.sum()),
                    events=int(y[mask].sum()),
                    observed=y[mask].mean(),
                    mean_prediction=p[mask].mean(),
                )
            )
    return rows


def month_weights(day, n_draws, seed):
    ids = pd.factorize(day.dt.to_period("M"))[0]
    months = int(ids.max() + 1)
    draws = np.random.default_rng(seed).multinomial(months, np.full(months, 1 / months), size=n_draws)
    for draw in draws:
        yield draw[ids]


def brier_comparison(y, p, references, day):
    """Paired test-month bootstrap on the same reports and fixed predictions."""
    squared_error = (p - y) ** 2
    deltas = {name: squared_error - (ref - y) ** 2 for name, ref in references.items()}
    weights = np.asarray(list(month_weights(day, 1000, seed=29)))
    result = {}
    for name, delta in deltas.items():
        draws = (weights @ delta) / weights.sum(axis=1)
        lo, hi = np.quantile(draws, [0.025, 0.975])
        result[name] = dict(difference=delta.mean(), lower=lo, upper=hi)
    return result


def evaluate(d, x, y, year):
    tr, te = split(d, year)
    est = fit(x[tr], y[tr])
    p = est.predict_proba(x[te])[:, 1]
    references = {
        "training_rate": np.full(te.sum(), y[tr].mean()),
        "size_only": fit(x[tr, -1:], y[tr]).predict_proba(x[te, -1:])[:, 1],
        "location_time": fit(x[tr, :-1], y[tr]).predict_proba(x[te, :-1])[:, 1],
    }
    summary = dict(
        train_start="2021-01-01",
        train_end=f"{year - 1}-11-30",
        test_start=f"{year}-01-01",
        test_end=f"{year}-11-30",
        training_n=int(tr.sum()),
        training_events=int(y[tr].sum()),
        test_n=int(te.sum()),
        test_events=int(y[te].sum()),
        **metrics(y[te], p),
        baselines={name: metrics(y[te], ref) for name, ref in references.items()},
        calibration=calibration(y[te], p),
        brier_difference=brier_comparison(y[te], p, references, d.loc[te, "day"]),
    )
    return summary, est


def train():
    source = json.loads(SOURCE.read_text())
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != source["sha256"]:
        raise ValueError("Fire-out snapshot checksum mismatch")
    d = pd.read_csv(DATA, parse_dates=["day", "out", "modified"])
    x = np.array([features(r.lat, r.lon, r.day.month, r.hour) + [size_feature(r.initial)] for r in d.itertuples()])
    y = d.large.to_numpy()
    prior = [evaluate(d, x, y, year)[0] for year in (2023, 2024, 2025)]
    summary, est = evaluate(d, x, y, 2026)
    tr, _ = split(d, 2026)
    draws = [
        coefficients(fit(x[tr], y[tr], w))
        for w in month_weights(d.loc[tr, "day"], 200, seed=28)
        if len(np.unique(y[tr][w > 0])) == 2
    ]
    density = d.loc[tr, ["lat", "lon"]].round(1).value_counts().sort_index()
    overlap = d[d.large_final.notna()]
    summary.update(
        threshold_acres=100,
        size_used=True,
        size_supported=True,
        size_note="WFIGS IncidentSize on reports marked out is a proxy. It can differ from FinalAcres.",
        scope="California wildfire reports marked out with a positive incident size and discovery acres between 0 and 100. Late and missing reports can bias these estimates.",
        interval="95% model uncertainty from training-month resampling. Excludes reporting bias.",
        baseline_brier=summary["baselines"]["training_rate"]["brier"],
        prior_years=prior,
        retrieved=source["retrieved"],
        final_overlap_n=len(overlap),
        threshold_disagreements=int((overlap.large != overlap.large_final).sum()),
    )
    artifact = dict(
        summary=summary,
        coef=coefficients(est),
        bootstrap=draws,
        density=[[lat, lon, int(count)] for (lat, lon), count in density.items()],
    )
    MODEL.write_text(json.dumps(artifact, allow_nan=False, separators=(",", ":")) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    if parser.parse_args().refresh:
        freeze(fetch_incidents(WHERE, FIELDS), pd.Timestamp.now(tz="UTC").isoformat())
    train()
