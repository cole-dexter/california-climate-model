"""Synthetic version ledgers for the optional as-of input check."""

import csv

import pytest

from scripts.pin_observations import HISTORY, PIN, SCHEDULE, SELECTION, audit, main, pin

T = "2024-06-02T01:00:00Z"
START = "2024-06-01T23:00:00Z"
EARLIER = "2024-06-01T22:00:00Z"
FUTURE = "2024-06-02T01:00:01Z"
OFFSET = "2024-06-01T18:00:00-07:00"
HASH = "a" * 64


def table(path, names, *rows):
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(names)
        writer.writerows(rows)
    return path


def test_selection_is_point_in_time_and_preserves_holes(tmp_path):
    v = [
        ("a", 1, EARLIER, EARLIER, "", HASH),
        ("a", 2, START, START, T, HASH),
        ("a", 3, START, T, "", HASH),
        ("b", 3, EARLIER, START, T, HASH),
    ]
    h = table(tmp_path / "history", HISTORY, *v)
    s = table(tmp_path / "schedule", SCHEDULE, ("b", T), ("a", OFFSET), ("missing", T))
    out = pin(h, s, max_age=7200)
    assert [r[2] for r in out] == ["3", "", ""]
    assert out[0][1] == "2024-06-02T01:00:00+00:00"
    assert all(r[2:6] == ("", "", "", "") for r in out[1:])
    assert "expires" not in PIN
    # Archiving the next revision cannot modify a previous forecast manifest.
    v[2] = ("a", 3, START, T, FUTURE, HASH)
    table(h, HISTORY, ("a", 4, START, FUTURE, "", "b" * 64), *reversed(v))
    assert out == pin(h, s, max_age=7200)
    assert pin(h, s, max_age=10800, processing=1)[0][2] == "1"
    assert pin(h, s, max_age=7200, processing=1)[0][2] == ""
    actual = table(tmp_path / "used", SELECTION, *[r[:4] for r in out])
    assert not any(audit(out, actual).values())
    table(actual, SELECTION, ("a", T, 4, HASH), ("b", T, "", ""), ("unknown", T, "", ""))
    assert audit(out, actual) == dict(mismatched=1, omitted=1, extra=1)


def test_cli_detects_changed_content_even_for_same_id(tmp_path):
    h = table(tmp_path / "versions.csv", HISTORY, ("a", 0, T, T, "", HASH))
    s = table(tmp_path / "times.csv", SCHEDULE, ("a", T))
    output = tmp_path / "frozen.csv"
    args = [str(h), str(s), "--max-age-seconds", "0"]
    main([*args, "--output", str(output)])
    with output.open() as f:
        rows = list(csv.reader(f))
    assert rows[0] == list(PIN) and rows[1][2:4] == ["0", HASH]
    with pytest.raises(SystemExit):
        main([*args, "--output", str(output)])
    logged = table(tmp_path / "model.csv", SELECTION, ("a", OFFSET, 0, HASH))
    main([*args, "--check", str(logged)])
    table(logged, SELECTION, ("a", T, 0, "c" * 64))
    with pytest.raises(SystemExit) as exc:
        main([*args, "--check", str(logged)])
    assert exc.value.code == 2


def test_verify_selected_files_before_writing_and_auditing(tmp_path):
    from datetime import datetime

    from src.data_ingestion.receipts import Edition, encode

    at = datetime.fromisoformat("2024-06-02T01:00:00+00:00")
    stored = Edition(at, encode({"stream": "a", "observed": at.isoformat(), "wood_moisture_pct": 11.0}))
    path = tmp_path / (stored.sha256 + ".json")
    args = [
        str(tmp_path / "versions"),
        str(table(tmp_path / "times", SCHEDULE, ("a", T), ("b", T))),
        "--max-age-seconds",
        "86400",
        "--verify-files",
        str(tmp_path),
    ]
    output = tmp_path / "frozen"
    used = table(tmp_path / "used", SELECTION, ("a", T, stored.key, stored.sha256), ("b", T, "", ""))
    for observed, available, payload in [
        (T, T, None),
        (T, T, b"changed"),
        (START, T, stored.payload),
        (START, START, stored.payload),
    ]:
        if payload:
            path.write_bytes(payload)
        table(tmp_path / "versions", HISTORY, ("a", stored.key, observed, available, "", stored.sha256))
        with pytest.raises(SystemExit):
            main([*args, "--output", str(output)])
        assert not output.exists()
    table(tmp_path / "versions", HISTORY, ("a", stored.key, T, T, "", stored.sha256))
    main([*args, "--output", str(output)])
    main([*args, "--check", str(used)])
    path.write_bytes(b"edited")
    with pytest.raises(SystemExit):
        main([*args, "--check", str(used)])


@pytest.mark.parametrize(
    "i,value", [(0, ""), (1, "-2"), (1, "01"), (2, FUTURE), (3, ""), (3, "2024-06-02T01:00:00"), (4, T), (5, "abc")]
)
def test_malformed_history_rejected(i, value, tmp_path):
    r = ["a", 1, START, T, "", HASH]
    r[i] = value
    h = table(tmp_path / "history", HISTORY, r)
    s = table(tmp_path / "times", SCHEDULE, ("a", T))
    with pytest.raises(ValueError):
        pin(h, s, max_age=7200)


def test_duplicate_versions_and_requests_fail_closed(tmp_path):
    r = ("a", 1, START, T, "", HASH)
    h = table(tmp_path / "history", HISTORY, r, r)
    s = table(tmp_path / "times", SCHEDULE, ("a", T))
    with pytest.raises(ValueError, match="Duplicate version"):
        pin(h, s, max_age=7200)
    table(h, HISTORY, r)
    table(s, SCHEDULE, ("a", T), ("a", OFFSET))
    with pytest.raises(ValueError, match="Duplicate issue"):
        pin(h, s, max_age=7200)
    table(s, SCHEDULE, ("a", T))
    manifest = pin(h, s, max_age=7200)
    f = table(tmp_path / "logged", SELECTION, ("a", T, 1, HASH), ("a", OFFSET, 1, HASH))
    with pytest.raises(ValueError, match="Duplicate logged"):
        audit(manifest, f)
    with pytest.raises(ValueError, match="Processing"):
        pin(h, s, max_age=7200, processing=7201)
