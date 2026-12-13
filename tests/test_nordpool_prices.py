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


def test_repeated_hour_sorted_before_cache_validation():
    zone = ZoneInfo("Europe/Stockholm")
    now = datetime(2026, 10, 25, tzinfo=zone)
    midnight = now.astimezone(timezone.utc)
    rows = []
    for i in range(100):
        start = midnight + timedelta(minutes=i * 15)
        rows.append(
            {
                "start": start.astimezone(zone).isoformat(),
                "end": (start + timedelta(minutes=15)).astimezone(zone).isoformat(),
                "price": i * 1000,
            }
        )
    rows.sort(key=lambda row: row["start"])
    slots = normalize_slots({"SE3": rows}, "SE3")
    assert valid_day(slots, now, now.date())
    assert [slot["value"] for slot in slots] == list(range(100))
    rows[1] = rows[0]
    assert not valid_day(normalize_slots({"SE3": rows}, "SE3"), now, now.date())
