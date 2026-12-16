"""Local receipt clocks must be observable, even with overlapping station windows."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from scripts.archive_wood_moisture import main
from scripts.pin_observations import pin, verify_files
from src.data_ingestion import wood_archive as wood

AT = datetime(2025, 7, 1, 16, 5, tzinfo=timezone.utc)
HEADER = "station,utc_valid,MMIRGZZ,MTIRGZZ\n"
ROW = "ATNC1,2025-07-01 15:54:00,{},98\n"


def sample(monkeypatch, value="12", minute=0, raw=None):
    def request(r):
        assert r.url.params["stations"] == "ATNC1"
        return httpx.Response(200, text=HEADER + ROW.format(value) if raw is None else raw)

    start = AT + timedelta(minutes=minute)
    times = iter([start, start + timedelta(seconds=2)])
    monkeypatch.setattr(wood, "_utc_now", lambda: next(times))
    with httpx.Client(transport=httpx.MockTransport(request)) as client:
        return wood.capture(client, ["ATNC1", "ATNC1"])


def test_wood_clock_and_corrections(monkeypatch, tmp_path):
    first = sample(monkeypatch)
    again = sample(monkeypatch, "12.0", 1)
    changed = sample(monkeypatch, "9", 2)
    invalid = sample(monkeypatch, "-99", 3)
    restored = sample(monkeypatch, "9", 4)
    assert first["received"] == "2025-07-01T16:05:02+00:00"
    receipts = [again, invalid, first, restored, changed]
    editions = list(wood.history(receipts).values())
    assert len(editions) == 3
    assert [json.loads(x.payload)["wood_moisture_pct"] for x in editions] == [12, 9, 9]
    assert editions[0].expires == editions[1].available
    assert editions[1].expires < editions[2].available
    for i, r in enumerate(receipts):
        (tmp_path / f"r{i}.json").write_text(json.dumps(r))
    out = tmp_path / "store"
    files = sorted(tmp_path.glob("r*.json"))
    cmd = ["history", *map(str, files), "--output", str(out)]
    main(cmd)
    with pytest.raises(SystemExit):
        main(cmd)
    schedule = tmp_path / "schedule.csv"
    stamps = [AT + timedelta(seconds=i) for i in [1, 2, 121, 122, 182, 242]]
    schedule.write_text("stream,issue\n" + "".join(f"ATNC1.MMIRGZZ,{t.isoformat()}\n" for t in stamps))
    rows = pin(out / "versions.csv", schedule, max_age=3600)
    assert verify_files(rows, out) == 3
    assert [r[3] for r in rows] == [
        "",
        editions[0].sha256,
        editions[0].sha256,
        editions[1].sha256,
        "",
        editions[2].sha256,
    ]
    assert rows[-1][2] != rows[-3][2]
    assert rows[1][4].endswith("15:54:00+00:00")
    for _, _, _, sha, *_ in rows:
        if sha:
            assert hashlib.sha256((out / (sha + ".json")).read_bytes()).hexdigest() == sha
    assert not pin(out / "versions.csv", schedule, max_age=60)[1][2]


def test_no_wood_channel_or_empty_value(monkeypatch):
    a = sample(monkeypatch, raw="station,utc_valid,MTIRGZZ\nATNC1,2025-07-01 15:54:00,98\n")
    b = sample(monkeypatch, "", 1)
    assert not wood.history([a, b])
    assert len(wood.history([sample(monkeypatch, "10"), b])) == 1


@pytest.mark.parametrize("bad", ["0", "101", "-1", "nan", "inf", "M"])
def test_wood_invalid_is_no_value(monkeypatch, bad):
    assert not wood.history([sample(monkeypatch, bad)])


@pytest.mark.parametrize(
    "raw",
    [
        "no data",
        HEADER + ROW.format(12) + ROW.format(13),
        HEADER + ROW.format(8).replace("ATNC1", "BAD01"),
        HEADER + ROW.format(10).replace("15:54", "16:06"),
        HEADER + ROW.format(18).replace("15:54", "10:04"),
        HEADER + ROW.format(12).strip() + ",more\n",
        HEADER + "ATNC1,2025-07-01 15:54:00,12\n",
    ],
)
def test_fail_closed_on_invalid_response(monkeypatch, raw):
    with pytest.raises(ValueError):
        sample(monkeypatch, raw=raw)


def test_wood_integrity(monkeypatch):
    receipt = sample(monkeypatch)
    for data in [dict(receipt, response=receipt["response"] + " "), dict(receipt, received=receipt["start"])]:
        with pytest.raises(ValueError):
            wood.history([data])
    with pytest.raises(ValueError):
        wood.history([receipt, receipt])
    monkeypatch.setattr(wood, "LIMIT", 12)
    with pytest.raises(ValueError, match="Oversized"):
        sample(monkeypatch)


@pytest.mark.parametrize(
    "stations,hours", [(["_ALL"], 1), (["ID,ID"], 1), ([], 2), (["ABC"] * 21, 1), (["ATNC1"], 25), (["ATNC1"], 0)]
)
def test_wood_request_size_is_limited(stations, hours):
    with pytest.raises(ValueError):
        wood.capture(None, stations, hours)
