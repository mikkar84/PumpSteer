from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.pumpsteer.utils import get_temperature


@pytest.mark.parametrize(
    ("selected", "values", "expected"),
    [
        ("a", {"a": "22"}, 22),
        (["a"], {"a": "22"}, 22),
        (["a", "b"], {"a": "22", "b": "24"}, 23),
        (["a", "b", "c"], {"a": "21", "b": "23", "c": "25"}, 23),
        (["a", "b", "c"], {"a": "21", "b": "unavailable", "c": "25"}, 23),
        (["a", "b"], {"a": "unknown", "b": "unavailable"}, None),
        (["a", "b"], {"a": "22"}, 22),
        (["a", "a", "b"], {"a": "22", "b": "24"}, 23),
        ([], {}, None),
    ],
)
def test_indoor_average(selected, values, expected):
    hass = Mock()
    states = {
        key: SimpleNamespace(state=value, attributes={})
        for key, value in values.items()
    }
    hass.states.get.side_effect = states.get
    assert get_temperature(hass, selected) == expected
