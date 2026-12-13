"""Observational response, paired evaluation and reset regression tests."""

import asyncio
import json

from test_brake_provenance import _cycle, _sensor

from custom_components.pumpsteer.heat_history import HeatHistory


def test_frozen_predictions_and_coverage():
    model = HeatHistory()
    for i in range(97):
        result = model.update(i * 900, 21, 21, 0, 1, "normal")
    assert result["count"] == 96
    assert result["minutes"] == result["inside"] == 1440
    assert result["next1"] == 21
    for i in range(97, 121):
        result = model.update(i * 900, 22, 21, 0, None, "normal")
    for h in (1, 3, 6):
        assert result[f"now{h}"] == result[f"base{h}"] == 1
        assert result[f"nown{h}"] == 1
    assert result["inside"] == 1095
    assert result["count"] == 96


def test_gaps_mode_and_restore():
    model = HeatHistory()
    for i, control in enumerate([1, 20, 20, None, 1]):
        model.update(i * 900, 21, 21, 0, control, "normal")
    model.update(5500, 21, 21, 0, 1, "normal")
    assert model.count == model.pauses == 1
    saved = json.loads(json.dumps(model.snapshot(("a",))))
    other = HeatHistory()
    other.restore(saved, ("b",), 6000)
    assert other.count == 0
    other.restore(saved, ("a",), 6000)
    assert other.count == 1 and other.anchor is None
    saved["matrix"][0][0] = float("nan")
    bad = HeatHistory()
    bad.restore(saved, ("a",), 6000)
    assert bad.count == 0


def test_reset_is_visible_after_cycle(monkeypatch):
    sensor, _ = _sensor()
    _cycle(sensor, monkeypatch, 0)
    sensor._history_ml.count = 125
    monkeypatch.setattr(sensor, "async_write_ha_state", lambda: None, raising=False)
    asyncio.run(sensor.async_reset_thermal_learning())
    stamp = sensor.extra_state_attributes["thermal_reset_at"]
    attrs = _cycle(sensor, monkeypatch, 15)
    assert attrs["thermal_reset_at"] == stamp
    assert attrs["heat_history"]["count"] == 0
    restore_module = __import__(
        "homeassistant.helpers.restore_state", fromlist=["ExtraStoredData"]
    )
    monkeypatch.setattr(restore_module, "ExtraStoredData", object, raising=False)
    assert sensor.extra_restore_state_data.as_dict()["response_history"]["count"] == 0
