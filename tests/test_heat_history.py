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


def test_learning_tracks_dispatch_instead_of_next_pi_request():
    model = HeatHistory()
    sent = None
    for t in range(0, 1801, 60):
        before = sent
        if t % 300 == 0:
            sent = t
        value, reason = model.feedback(
            before, sent, -1 if t == sent else -0.5, t, 300, True, -1, 0
        )
        report = model.update(t, 23.7, 23, -4.4, value, "normal", reason)
    assert report["count"] == 2
    assert report["feedback"] == "held"
    assert model.feedback(sent, sent, -1, 2100, 300, True, -1, 2100) == (
        None,
        "dispatch",
    )


def test_feedback_faults_break_training():
    for healthy, value, stamp, reason in [
        (False, 1, 300, "guard"),
        (True, 2, 300, "mismatch"),
        (True, 1, -4000, "stale"),
    ]:
        model = HeatHistory()
        model.feedback(None, 0, 1, 0, 300, True, 1, 0)
        model.update(0, 21, 21, 0, 1, "normal")
        control, status = model.feedback(0, 300, 1, 300, 300, healthy, value, stamp)
        assert control is None and status == reason
        model.update(300, 21, 21, 0, control, "normal", status)
        assert model.anchor is None


def test_delayed_echo_cannot_train_until_confirmed():
    model = HeatHistory()
    model.update(0, 21, 21, 0, 1, "normal")
    val, reason = model.feedback(600, 900, 2, 900, 300, True, 1, 850)
    assert reason == "pending"
    assert model.update(900, 21, 21, 0, val, "normal", reason)["count"] == 0
    val, reason = model.feedback(900, 900, 3, 960, 300, True, 2, 950)
    assert model.update(960, 21, 21, 0, val, "normal", reason)["count"] == 1
