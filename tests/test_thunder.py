from datetime import datetime, timedelta, timezone

import pytest
from src.climate.hazards import HazardRequest, outlook
from src.data_ingestion.thunder import periods


@pytest.mark.parametrize("hours,expected", [(-0.01, 0), (1, 1), (25, 0)])
def test_nws_valid_period_is_preserved(hours, expected):
    now = datetime(2026, 6, 2, 0, tzinfo=timezone.utc)
    reported = {
        "updateTime": (now - timedelta(hours=hours)).isoformat(),
        "probabilityOfThunder": {
            "values": [
                {"validTime": "2026-06-01T18:00Z/P1DT6H", "value": 15},
                {"validTime": "2026-06-02T00:00Z/PT3H", "value": None},
                {"validTime": "2026-06-02T00:00Z/PT3H", "value": 125},
            ]
        },
    }
    rows = periods(reported, now)
    assert len(rows) == expected
    if rows:
        assert rows[0]["end"] == "2026-06-03T00:00:00+00:00"
        assert rows[0]["thunder_pct"] == 15


def test_hourly_versus_period_lightning():
    request = HazardRequest(
        timeline=[
            dict(timestamp="2026-06-02T01:00Z", precipitation_mm_hr=0, thunder_period_pct=15),
            dict(timestamp="2026-06-02T02:00Z", precipitation_mm_hr=3, thunder_period_pct=15),
            dict(
                timestamp="2026-06-02T03:00Z",
                precipitation_mm_hr=0,
                thunder_period_pct=15,
                lightning_probability_pct=40,
            ),
        ]
    )
    values = [row["hazards"]["dry_lightning"] for row in outlook(request)["hourly"]]
    assert [v["value"] for v in values] == [15, 0, 40]
    assert "proxy" in values[0]["detail"] and "thunder_period_pct" not in values[2]["metrics"]
