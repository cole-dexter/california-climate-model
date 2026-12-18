"""Local estimates and prospective verification. No outside services or real addresses."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.main import app
from src.data_ingestion import blend
from src.db import database as db
from src.db.models import LocalRecord
from src.fire_risk import local_archive as ledger, local_outlook as local, local_discovery as ld

DAY = date(2026, 3, 8)
NOW = datetime(2026, 3, 8, 10, tzinfo=timezone.utc)
START = NOW + timedelta(hours=2)
POINT = (39.754, -121.615)


def bulletin(day=DAY, site="KOVE", version="V4.2 "):
    leads = list(range(6, 55, 3))
    data = dict(
        FHR=leads,
        UTC=[(6 + h) % 24 for h in leads],
        TMP=[99, 106, 109] + [75] * 14,
        DPT=32,
        WSP=10,
        GST=12,
        WDR=9,
        P06=40,
        Q06=2,
        T03=[0, 40] + [0] * 15,
        T06=0,
    )
    out = [f" {site}   NBM  {version}NBS GUIDANCE    {day:%m/%d/%Y}  0600 UTC"]
    for key, val in data.items():
        values = val if isinstance(val, list) else [val] * 17
        out.append(
            f" {key} "
            + "".join("   " if key in ("P06", "Q06", "T06") and i % 2 else f"{v:3}" for i, v in enumerate(values))
        )
    return ("\n".join(out) + "\n").encode()


def sample(day=DAY, stations=("KOVE",)):
    raw = b"".join(bulletin(day, site) for site in stations)
    when = blend.cycle_at(day)
    src = dict(
        source=blend.url(day),
        cycle=when.isoformat(),
        published=(when + timedelta(hours=1)).isoformat(),
        requested=(when + timedelta(hours=2)).isoformat(),
        received=(when + timedelta(hours=2, minutes=1)).isoformat(),
        selected_sha256=blend.digest(raw),
    )
    return src, blend.unpack(raw, day, stations), raw


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    engine = db._build_engine(f"sqlite:///{tmp_path}/local.db")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    db.init_db()
    monkeypatch.setattr(blend, "_cached", None)
    monkeypatch.setattr(blend, "_utcnow", lambda: NOW)
    monkeypatch.setattr(local, "utcnow", lambda: NOW)
    monkeypatch.setattr(blend, "download", Mock(side_effect=AssertionError("Unmocked NBS download")))
    monkeypatch.delenv("CLIMATE_CACHE_DIR", raising=False)
    yield
    engine.dispose()


def test_format_units_and_valid_times():
    assert b"106109" in bulletin()
    data = blend.unpack(bulletin(version=""), DAY, ["KOVE"])["KOVE"]
    assert data.shape == (8, 17) and data[0, 2] == 109 and data[5, 1] == blend.MISSING
    first = ld.weather(data[None, :, :9], [50])[0, 0]
    x = dict(zip(ld.DYNAMIC, first))
    assert x["temp_c"] == pytest.approx(((99 + 106) / 2 - 32) * 5 / 9)
    assert x["eastward"] == pytest.approx(-5.14444)
    assert x["thunder_pct"] == 40 and x["rain_mm"] == pytest.approx(0.508)
    assert x["daily_rain"] == pytest.approx(4 * 0.508)
    assert x["dry_thunder"] == pytest.approx(24)
    # Midpoint 10:30 UTC crosses the US spring gap. The UTC window is still 24 hours.
    assert ld.calendar([date(2026, 3, 6), date(2026, 3, 7)])[:, -1, 2].tolist() == [2, 3]
    with pytest.raises(ValueError):
        ld.weather(data[None, :, :8], [0])


@pytest.mark.parametrize(
    "bad",
    [
        bulletin() * 2,
        bulletin(version="").replace(b"0600 UTC", b"1200 UTC"),
        bulletin()[:-1],
        bulletin().replace(b"  6  9 12", b"  7  9 12"),
        bulletin().replace(b" P06  40", b" P06 999"),
        bulletin(DAY - timedelta(days=1)),
    ],
)
def test_incomplete_inconsistent_or_duplicate(bad):
    with pytest.raises(ValueError):
        blend.unpack(bad, DAY, ["KOVE"])


def test_cache_keeps_original_received_and_invalidates_bad_hash(monkeypatch, tmp_path):
    src, records, raw = sample()
    monkeypatch.setenv("CLIMATE_CACHE_DIR", str(tmp_path / "weather"))
    blend.download.side_effect = None
    blend.download.return_value = (src, raw)
    assert set(blend.read_cycle(DAY, ["KOVE"])[1]) == set(records)
    monkeypatch.setattr(blend, "_cached", None)
    assert blend.read_bulletin(DAY, ["KOVE"])[2] == raw
    assert blend.download.call_count == 1
    monkeypatch.setattr(blend, "_cached", None)
    monkeypatch.setattr(blend.product_cache, "read", lambda k: b"broken")
    assert blend.read_cycle(DAY, ["KOVE"])[0] == src and blend.download.call_count == 2


def test_monotone_edges_and_finite_values():
    definition = dict(features=["a"], trees=[[[0, 1, 1, 2], [2.5], [-2.5]]])
    forest = ld.Forest(definition)
    assert forest.predict(np.asarray([[1.0], [1.00000001]])).tolist() == [2.5, -2.5]
    for bad in ([[0, 0, 0, 0]], [[1, 0, 1, 1], [0]], [[np.inf]], [[0, 0, 1, 2], [0]]):
        with pytest.raises(ValueError):
            ld.Forest(dict(definition, trees=[bad]))
    with pytest.raises(ValueError):
        forest.predict(np.array([[np.nan]]))
    if forest.native is not None:
        with pytest.raises(ValueError):
            forest.native.predict(b"broken")


def test_forecast_all_tiles_parity_and_probability_mass():
    m = local.model()
    _, records, _ = sample(stations=m.stations)
    a = m.predict(DAY, records)
    b = m.predict(DAY, records, native=False)
    assert len(a["tiles"]) == 943 and len(m.indices) == 1157
    for k in local.MODELS:
        np.testing.assert_array_equal(a[k]["hourly"], b[k]["hourly"])
        for unit in ("hourly", "three_hour"):
            np.testing.assert_allclose(1 - (1 - a[k][unit]).prod(axis=1), a[k]["daily"], atol=1e-14)
    assert (m.grid["ranks"] != 255).sum() == 412568


def test_outlook_uses_future_hours_and_checks_coverage(monkeypatch):
    monkeypatch.setattr(blend, "read_bulletin", lambda day, _: sample(day))
    data = local.outlook(*POINT)
    assert data["status"] == "available" and not data["notifications"]
    assert data["context"]["tile"] == 2213
    f = data["forecast"]
    assert f["start"] == START.isoformat() and f["second_day_hours"] == 0
    assert len(f["hours"]) == 24 and f["hours"][0]["thunder_pct"] == 40
    assert f["weather"] == pytest.approx(1 - np.prod([1 - h["weather"] for h in f["hours"]]))
    now = START + timedelta(hours=3, minutes=1)
    monkeypatch.setattr(local, "utcnow", lambda: now)
    f = local.outlook(*POINT)["forecast"]
    assert f["second_day_hours"] == 4 and datetime.fromisoformat(f["start"]) > now
    assert f["hours"][-1]["guidance_day"] == 2
    assert local.outlook(39, -115)["status"] == "outside_mask"
    m = local.model()
    i = next(i for i, v in enumerate(m.grid["distance"]) if v > ld.SITE_LIMIT_M and m.grid["ranks"][i, 10, 10] != 255)
    assert local.outlook(*m.grid["centers"][i])["status"] == "distant_station"


def test_no_forecast_with_outage_wrong_receipt_or_station(monkeypatch):
    monkeypatch.setattr(local, "utcnow", lambda: START)
    monkeypatch.setattr(blend, "read_bulletin", Mock(side_effect=httpx.ReadTimeout("offline")))
    assert local.outlook(*POINT)["status"] == "source_unavailable"
    meta, data, raw = sample()
    monkeypatch.setattr(
        blend, "read_bulletin", lambda *_: (dict(meta, received=(START + timedelta(hours=1)).isoformat()), data, raw)
    )
    assert local.outlook(*POINT)["forecast"] is None
    monkeypatch.setattr(blend, "read_bulletin", lambda *_: sample(stations=["KSFO"]))
    assert local.outlook(*POINT)["status"] == "missing_station"


def test_api_no_network_map_and_archive_date_rejection():
    client = TestClient(app)
    body = dict(latitude=POINT[0], longitude=POINT[1], fetch=False)
    res = client.post("/api/v1/local/outlook", json=body)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert res.json()["status"] == "map_only"
    assert client.post("/api/v1/local/outlook", json={**body, "issued": "2026-02-01"}).status_code == 422


def save(monkeypatch):
    monkeypatch.setattr(blend, "read_bulletin", lambda *_: sample())
    with db.get_session() as s:
        res = ledger.issue(s)
        assert res["status"] == "saved" and res["abstained"] > 0
        s.flush()
        assert ledger.issue(s)["status"] == "existing"
    return res


def inventory(*, empty=False, partial=False, changing=False, late=False):
    ids = [1, 2]

    def respond(request):
        nonlocal ids
        if "returnIdsOnly" in request.url.params:
            snapshot = ids
            if changing:
                ids = [1, 3]
            return httpx.Response(200, json=dict(objectIds=[] if empty else snapshot))
        when = START + (timedelta(days=1) if late else timedelta(0))
        feats = [
            dict(
                attributes=dict(
                    OBJECTID=k,
                    IrwinID="event" if k == 1 else "EVENT",
                    InitialLatitude=POINT[0],
                    InitialLongitude=POINT[1],
                    FireDiscoveryDateTime=when.timestamp() * 1000,
                )
            )
            for k in ids
        ]
        return httpx.Response(200, json=dict(features=feats, exceededTransferLimit=partial))

    return httpx.Client(transport=httpx.MockTransport(respond))


def test_ledger_before_after_and_deduplicated(monkeypatch):
    res = save(monkeypatch)
    with db.get_session() as s, inventory() as c:
        assert ledger.verify(s, c)["due"] == 0
        assert ledger.report(s)["statuses"] == {"maturing": 1}
        monkeypatch.setattr(local, "utcnow", lambda: START + timedelta(days=8))
        assert ledger.verify(s, c)["results"][0]["status"] == "saved"
        assert ledger.verify(s, c)["due"] == 0
        result = ledger.report(s)
        score = result["scores"][0]
        assert result["missed_dates"] == 8
        assert score["event_days"] == 1 and score["reports"] == 1 and score["tile_days"] == res["supported"]
        assert 0 < score["weather"]["brier"] < 1
        s.get(LocalRecord, (DAY, "issue")).sha256 = "1" * 64
        s.flush()
        assert ledger.report(s)["statuses"] == {"invalid": 1}


@pytest.mark.parametrize("case", ["empty", "partial", "changing", "late"])
def test_no_quiet_days_from_incomplete_or_wrong_records(case, monkeypatch):
    save(monkeypatch)
    monkeypatch.setattr(local, "utcnow", lambda: START + timedelta(days=8))
    with db.get_session() as s, inventory(**{case: True}) as c:
        assert ledger.verify(s, c)["results"][0]["status"] == "pending_review"
        report = ledger.report(s)
        assert report["statuses"] == {"due": 1} and not report["scores"]


def test_no_backfill_or_issue_completed_too_late(monkeypatch):
    monkeypatch.setattr(blend, "read_bulletin", lambda *_: sample())
    with db.get_session() as s:
        monkeypatch.setattr(local, "utcnow", Mock(side_effect=[NOW, NOW, START, START]))
        assert ledger.issue(s)["status"] == "clock_changed"
        assert s.get(LocalRecord, (DAY, "issue")) is None
        monkeypatch.setattr(local, "utcnow", lambda: START)
        assert ledger.issue(s)["status"] == "outside_issue_window"
        assert ledger.report(s)["issues"] == 0


def test_only_one_successful_issue_across_workers(monkeypatch):
    monkeypatch.setattr(blend, "read_bulletin", lambda *_: sample())

    def compete(_):
        with db.get_session() as s:
            return ledger.issue(s)["status"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sorted(pool.map(compete, range(3))) == ["existing", "existing", "saved"]


def test_prior_cache_outage_and_clock_boundaries(monkeypatch, tmp_path):
    """A saved 54 h product survives restart. A new locked issue can never use it."""
    monkeypatch.setenv("CLIMATE_CACHE_DIR", str(tmp_path / "weather"))
    meta, _, raw = sample()
    blend.download.side_effect = None
    blend.download.return_value = meta, raw
    assert local.outlook(*POINT)["status"] == "available"
    monkeypatch.setattr(blend, "_cached", None)
    blend.download.side_effect = httpx.ReadTimeout("offline")
    now = START + timedelta(hours=21, minutes=4)
    monkeypatch.setattr(blend, "_utcnow", lambda: now)
    monkeypatch.setattr(local, "utcnow", lambda: now)
    result = local.outlook(*POINT)
    assert result["source"]["received"] == meta["received"]
    assert result["forecast"]["prior_cycle"]
    assert len(result["forecast"]["hours"]) == 24
    assert result["forecast"]["second_day_hours"] == 22
    with db.get_session() as session:
        assert ledger.issue(session)["status"] == "source_or_model_unavailable"
        assert ledger.report(session)["issues"] == 0
    now = START + timedelta(hours=27, seconds=1)
    short = local.outlook(*POINT)["forecast"]
    assert short["window"] == "partial"
    assert len(short["hours"]) == short["second_day_hours"] == 20
    assert short["end"] == (START + timedelta(hours=48)).isoformat()
    assert short["weather"] == pytest.approx(1 - np.prod([1 - h["weather"] for h in short["hours"]]))
    assert all(h["guidance_day"] == 2 and datetime.fromisoformat(h["start"]) > now for h in short["hours"])
    now = START + timedelta(hours=47)
    assert len(local.outlook(*POINT)["forecast"]["hours"]) == 1
    now += timedelta(seconds=1)
    assert local.outlook(*POINT)["forecast"] is None
    now = START + timedelta(hours=48)
    with pytest.raises(ValueError, match="validity period"):
        blend.saved_cycle(DAY, local.model().stations)
    assert sum(call.args[0] == DAY for call in blend.download.call_args_list) == 1


def test_saved_lookup_never_fetches_or_uses_a_late_product(monkeypatch):
    with pytest.raises(ValueError, match="No saved"):
        blend.saved_cycle(DAY, ["KOVE"])
    blend.download.assert_not_called()
    src, _, raw = sample()
    late = START + timedelta(seconds=1)
    monkeypatch.setattr(blend, "_utcnow", lambda: late + timedelta(minutes=2))
    blend.download.side_effect = None
    blend.download.return_value = dict(src, published=late.isoformat(), received=late.isoformat()), raw
    with pytest.raises(ValueError, match="Late"):
        blend.read_cycle(DAY, ["KOVE"])
    assert blend._cached is None
