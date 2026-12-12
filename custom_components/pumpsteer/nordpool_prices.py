"""Read official Home Assistant Nord Pool day-ahead prices."""
import asyncio
from datetime import datetime, timedelta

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


class NordPoolPrices:
    """Cache successful day-ahead responses; throttle unsuccessful requests."""

    def __init__(self):
        self.days = {}
        self.attempts = {}

    async def async_get(self, hass, now, area="SE3"):
        entries = [
            entry
            for entry in hass.config_entries.async_entries("nordpool")
            if entry.state.value == "loaded"
        ]
        if len(entries) != 1:
            return [], []
        entry_id = entries[0].entry_id
        dates = [now.date(), now.date() + timedelta(days=1)]
        for day in dates:
            key = (entry_id, area, day)
            previous = self.attempts.get(key)
            if key in self.days:
                continue
            if previous is not None and 0 <= (now - previous).total_seconds() < 900:
                continue
            self.attempts[key] = now
            slots = await async_fetch_day(hass, entry_id, day, area)
            if slots:
                self.days[key] = slots
        keys = [(entry_id, area, day) for day in dates]
        self.days = {key: value for key, value in self.days.items() if key in keys}
        self.attempts = {
            key: value for key, value in self.attempts.items() if key in keys
        }
        return self.days.get(keys[0], []), self.days.get(keys[1], [])
