"""Perimeter input availability begins at receipt even for historical stamps."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from scripts.archive_perimeters import main
from scripts.pin_observations import pin, verify_files
from src.data_ingestion import perimeter_archive as per
from src.data_ingestion.receipts import digest, encode

AT = datetime(2026, 7, 15, 10, tzinfo=timezone.utc)
UID = "00000000-FEED-4BEE-ACED-111111111111"
OTHER = "11111111-FEED-4BEE-ACED-222222222222"


def feature(oid=12, minute=-20, edited=-10, **updates):
    def ms(t):
        return int((AT + timedelta(minutes=t)).timestamp() * 1000) if t is not None else None

    props = dict(
        per.PUBLIC,
        OBJECTID=oid,
        poly_IRWINID="{" + UID + "}",
        poly_SourceGlobalID=OTHER,
        poly_SourceOID=9,
        poly_PolygonDateTime=ms(minute),
        poly_DateCurrent=ms(edited),
        poly_Source="2026 NIFS",
    )
    props.update(updates)
    return dict(
        type="Feature",
        id=oid,
        properties=props,
        geometry=dict(type="Polygon", coordinates=[[[-120, 37], [-120, 37.1], [-119.8, 37], [-120, 37]]]),
    )


def receipt(monkeypatch, features, delay=0, **extra):
    def handler(req):
        assert req.method == "GET" and str(req.url).split("?")[0] == per.SOURCE
        assert UID in req.url.params["where"]
        assert "poly_FeatureAccess='Public'" in req.url.params["where"]
        assert "poly_FeatureStatus='Approved'" in req.url.params["where"]
        assert req.url.params["outSR"] == "4326"
        return httpx.Response(200, json=dict(type="FeatureCollection", features=features, **extra))

    end = AT + timedelta(minutes=delay)
    times = iter([end - timedelta(seconds=3), end])
    monkeypatch.setattr(per, "_now", lambda: next(times))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return per.capture(client, UID.lower())


def test_local_availability_replacement_withdrawal_and_reappearance(monkeypatch, tmp_path):
    batch = [feature()]
    updated = feature()
    # Simulate a source change even though the identifying fields were untouched.
    updated["geometry"]["coordinates"][0][1][1] = 37.15
    docs = [receipt(monkeypatch, rows, minute) for minute, rows in enumerate([batch, batch, [updated], [], [updated]])]
    snapshots = list(per.history(reversed(docs)).values())
    one, two, three = snapshots
    assert one.available == AT and one.expires == two.available == AT + timedelta(minutes=2)
    assert two.expires == AT + timedelta(minutes=3) and three.expires is None
    assert two.sha256 == three.sha256 and two.key != three.key and one.sha256 != two.sha256
    paths = []
    for i, doc in enumerate(docs):
        f = tmp_path / f"r{i}.json"
        f.write_text(json.dumps(doc))
        paths.append(str(f))
    store = tmp_path / "store"
    args = ["history", *paths, "--output", str(store)]
    main(args)
    with pytest.raises(SystemExit):
        main(args)
    schedule = tmp_path / "requests.csv"
    times = [AT + timedelta(seconds=x) for x in [-1, 0, 119, 120, 180, 240]]
    schedule.write_text("stream,issue\n" + "".join(f"WFIGS.{UID},{t.isoformat()}\n" for t in times))
    rows = pin(store / "versions.csv", schedule, max_age=3600)
    assert verify_files(rows, store) == 3
    assert [r[3] for r in rows] == ["", one.sha256, one.sha256, two.sha256, "", three.sha256]
    for row in rows:
        if row[3]:
            raw = (store / (row[3] + ".json")).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == row[3]
            assert json.loads(raw)["type"] == "Feature" and json.loads(raw)["observed"] == row[4]
    assert not any(row[2] for row in pin(store / "versions.csv", schedule, max_age=60))
    delayed = pin(store / "versions.csv", schedule, max_age=3600, processing=1)
    assert [bool(r[2]) for r in delayed] == [False, False, True, False, False, False]


def test_time_filters_and_tie_order(monkeypatch):
    cases = [
        feature(1, -2, -1),
        feature(2, -2, -1),
        feature(3, -2, -2),
        feature(4, -3, 0),
        feature(5, -1, 1),
        feature(6, -1, -2),
        feature(7, None, 0),
        feature(8, -1, None),
        feature(9, -600, 0),
        feature(10, -1, 0, poly_Source="2025 NIFS"),
    ]
    cases[1]["geometry"] = {"type": "MultiPolygon", "coordinates": [cases[1]["geometry"]["coordinates"]]}
    s = per.snapshot(receipt(monkeypatch, list(reversed(cases))))
    assert (s.eligible, s.total) == (4, 10)
    assert json.loads(s.payload)["id"] == 2
    assert not per.history([receipt(monkeypatch, [feature(edited=None)])])


@pytest.mark.parametrize(
    "changed",
    [
        {"poly_IRWINID": OTHER},
        {"poly_FeatureStatus": "Draft"},
        {"poly_FeatureAccess": "Private"},
        {"poly_DeleteThis": "Yes"},
        {"poly_IsVisible": "No"},
        {"poly_Source": "other"},
        {"extra": 42},
    ],
)
def test_query_mismatch_rejected(monkeypatch, changed):
    with pytest.raises(ValueError):
        receipt(monkeypatch, [feature(**changed)])


@pytest.mark.parametrize("invalid", ["", "not-an-irwin-id", "0" * 32, UID + " OR 1=1"])
def test_parse_before_request(invalid):
    with pytest.raises(ValueError):
        per.capture(None, invalid)


def test_bad_response_never_creates_an_apparent_withdrawal(monkeypatch):
    for extra in [
        dict(exceededTransferLimit=True),
        dict(error={"code": 503}),
        dict(properties={"exceededTransferLimit": True}),
        dict(crs={"properties": {"name": "EPSG:3857"}}),
    ]:
        with pytest.raises(ValueError):
            receipt(monkeypatch, [], **extra)
    for coords in ([[0, 0], [1, 1], [2, 2], [3, 3]], [[-400, 1], [2, 3], [0, 1], [-400, 1]]):
        bad = feature()
        bad["geometry"]["coordinates"] = [coords]
        with pytest.raises(ValueError):
            receipt(monkeypatch, [bad])
    with pytest.raises(ValueError):
        receipt(monkeypatch, [feature(), feature()])
    monkeypatch.setattr(per, "MAX_FEATURES", 1)
    with pytest.raises(ValueError):
        receipt(monkeypatch, [feature(), feature(2)])
    monkeypatch.setattr(per, "LIMIT", 20)
    with pytest.raises(ValueError):
        receipt(monkeypatch, [])


def test_receipt_checks(monkeypatch):
    good = receipt(monkeypatch, [feature()])
    with pytest.raises(ValueError):
        per.history([good, good])
    with pytest.raises(ValueError):
        per.history([dict(good, response=good["response"] + " ")])
    with pytest.raises(ValueError):
        per.history([dict(good, received=good["requested"])])
    for override in [
        dict(requested=(AT + timedelta(seconds=1)).isoformat()),
        dict(source="unrelated"),
        dict(received="2026-01-01"),
        dict(params={}),
    ]:
        changed = {**good, **override}
        changed.pop("receipt_sha256")
        changed["receipt_sha256"] = digest(encode(changed))
        with pytest.raises(ValueError):
            per.history([changed])


def test_http_error_writes_no_file(tmp_path, monkeypatch):
    output = tmp_path / "new.json"

    def fail(*args, **kwargs):
        raise httpx.ReadTimeout("Connection issue")

    monkeypatch.setattr(per, "fetch_bytes", fail)
    with pytest.raises(SystemExit):
        main(["capture", UID, "--output", str(output)])
    assert not output.exists()
