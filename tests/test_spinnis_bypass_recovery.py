from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.pumpsteer.utils import get_recovery_weather_temperature


@pytest.mark.parametrize(
    ("value", "unit", "age", "status", "restored", "expected"),
    [
        (-2, "°C", 60, "cloudy", False, -2),
        (32, "°F", 60, "cloudy", False, 0),
        (4, "°C", 3601, "cloudy", False, None),
        (4, "°C", -1, "cloudy", False, None),
        (4, "°C", 10, "unavailable", False, None),
        (4, "°C", 10, "cloudy", True, None),
        (4, None, 10, "cloudy", False, None),
        ("nan", "°C", 10, "cloudy", False, None),
        (30, "°C", 10, "cloudy", False, None),
        (-25, "°C", 10, "cloudy", False, None),
    ],
)
def test_weather_recovery(value, unit, age, status, restored, expected):
    now = datetime.now(timezone.utc)
    hass = Mock()
    hass.states.get.return_value = SimpleNamespace(
        state=status,
        last_updated=now - timedelta(seconds=age),
        attributes={
            "temperature": value,
            "temperature_unit": unit,
            "restored": restored,
        },
    )
    assert get_recovery_weather_temperature(hass, "weather.home", now) == expected
    assert get_recovery_weather_temperature(hass, "sensor.other", now) is None
