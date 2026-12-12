"""Tests for the official Nord Pool service adapter."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.pumpsteer.nordpool_prices import normalize_slots, valid_day


@pytest.mark.parametrize("month,day,count", [(12, 12, 96), (3, 29, 92), (10, 25, 100)])
def test_complete_local_day(month, day, count):
    now = datetime(2026, month, day, tzinfo=ZoneInfo("Europe/Stockholm"))
    start = now.astimezone(timezone.utc)
    rows = [
        {
            "start": (start + timedelta(minutes=15 * i)).isoformat(),
            "end": (start + timedelta(minutes=15 * (i + 1))).isoformat(),
            "price": -250 if i == 0 else 1000,
        }
        for i in range(count)
    ]
    slots = normalize_slots({"SE3": rows}, "SE3")
    assert slots[0]["value"] == -0.25
    assert slots[1]["value"] == 1
    assert valid_day(slots, now, now.date())
    assert not valid_day(slots[:-1], now, now.date())
    assert not valid_day(slots, now, now.date() + timedelta(days=1))


def test_invalid_response():
    assert normalize_slots({"SE4": []}, "SE3") == []
    assert normalize_slots({"SE3": [{"price": 100}]}, "SE3") == []
