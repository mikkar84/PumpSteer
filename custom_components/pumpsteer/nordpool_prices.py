"""Read official Home Assistant Nord Pool day-ahead prices."""

import asyncio
from datetime import datetime, timedelta, timezone

from .timing import elapsed_seconds
from .utils import safe_float


def normalize_slots(response, area):
    """Convert SEK/MWh into timestamped SEK/kWh slots."""
    if not isinstance(response, dict):
        return []
    rows = response.get(area)
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if not isinstance(row, dict):
            return []
        try:
            start = datetime.fromisoformat(str(row["start"]))
            end = datetime.fromisoformat(str(row["end"]))
            price = safe_float(row["price"])
            if (
                start.utcoffset() is None
                or end.utcoffset() is None
                or end <= start
                or price is None
            ):
                return []
        except (KeyError, ValueError, TypeError):
            return []
        result.append(
            {"start": start.isoformat(), "end": end.isoformat(), "value": price / 1000}
        )
    # Sort before validating the cache, including both offsets of a repeated hour.
    result.sort(
        key=lambda row: datetime.fromisoformat(row["start"]).astimezone(timezone.utc)
    )
    return result


async def async_fetch_day(hass, entry_id, day, area):
    """Call the installed integration; failures leave the fallback available."""
    try:
        response = await asyncio.wait_for(
            hass.services.async_call(
                "nordpool",
                "get_prices_for_date",
                {
                    "config_entry": entry_id,
                    "date": day.isoformat(),
                    "areas": [area],
                    "currency": "SEK",
                },
                blocking=True,
                return_response=True,
            ),
            timeout=10,
        )
    except Exception:
        return []
    return normalize_slots(response, area)


def valid_day(slots, now, day):
    """Require a complete, contiguous local day of 15-minute slots."""
    start = now.replace(
        year=day.year,
        month=day.month,
        day=day.day,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    end = (start + timedelta(days=1)).astimezone(timezone.utc)
    cursor = start.astimezone(timezone.utc)
    if not slots or now.utcoffset() is None:
        return False
    try:
        for slot in slots:
            a = datetime.fromisoformat(slot["start"])
            b = datetime.fromisoformat(slot["end"])
            if (
                a.utcoffset() is None
                or b.utcoffset() is None
                or a != cursor
                or b - a != timedelta(minutes=15)
                or safe_float(slot["value"]) is None
            ):
                return False
            cursor = b
    except (TypeError, KeyError, ValueError):
        return False
    return cursor == end


class NordPoolPrices:
    """Cache successful day-ahead responses; throttle unsuccessful requests."""

    def __init__(self):
        self.days = {}
        self.attempts = {}
        self.store = None
        self.loaded = False

    async def async_get(self, hass, now, area="SE3"):
        if not self.loaded:
            try:
                from homeassistant.helpers.storage import Store

                self.store = Store(hass, 1, "pumpsteer.nordpool_prices")
                saved = await self.store.async_load() or {}
                for key, slots in saved.items():
                    if isinstance(slots, list):
                        self.days[key] = slots
            except Exception:
                pass
            self.loaded = True
        entries = [
            entry
            for entry in hass.config_entries.async_entries("nordpool")
            if entry.state.value == "loaded"
        ]
        if len(entries) != 1:
            return [], []
        entry_id = entries[0].entry_id
        changed = False
        dates = [now.date(), now.date() + timedelta(days=1)]
        for day in dates:
            key = f"{entry_id}:{area}:{day.isoformat()}"
            previous = self.attempts.get(key)
            if valid_day(self.days.get(key, []), now, day):
                continue
            if previous is not None and 0 <= elapsed_seconds(now, previous) < 900:
                continue
            self.attempts[key] = now
            slots = await async_fetch_day(hass, entry_id, day, area)
            if valid_day(slots, now, day):
                self.days[key] = slots
                changed = True
        keys = [f"{entry_id}:{area}:{day.isoformat()}" for day in dates]
        if changed and self.store is not None:
            try:
                await self.store.async_save(
                    {key: value for key, value in self.days.items() if key in keys}
                )
            except Exception:
                pass
        self.days = {key: value for key, value in self.days.items() if key in keys}
        self.attempts = {k: self.attempts[k] for k in keys if k in self.attempts}
        result = []
        for key, day in zip(keys, dates):
            slots = self.days.get(key, [])
            result.append(slots if valid_day(slots, now, day) else [])
        return result[0], result[1]
