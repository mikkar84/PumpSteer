"""Read official Home Assistant Nord Pool day-ahead prices."""
import asyncio
from datetime import datetime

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
