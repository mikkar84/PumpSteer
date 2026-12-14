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


def test_recover_held_after_restart_only_with_receiver_evidence():
    model = HeatHistory()
    sent = None
    for t in range(1200, 3600, 60):
        before = sent
        if t % 300 == 0:
            sent = t
        value, reason = model.feedback(before, sent, 20, t, 300, True, 20, 0, 1450)
        report = model.update(t, 23.7, 23, -4, value, "braking", reason)
        if t < 1500:
            assert report["active"] == 0
    assert report["count"] == 2 and report["pauses"] == 2
    assert model.feedback(sent, 3600, 20, 3600, 300, True, 20, 0, 3599) == (
        None,
        "stale",
    )


def test_no_requalification_on_missing_or_invalid_evidence():
    for stamp in (None, 1199, 1200, 1501):
        m = HeatHistory()
        m.feedback(None, 1200, 20, 1200, 300, True, 20, 0)
        assert m.feedback(1200, 1500, 20, 1500, 300, True, 20, 0, stamp) == (
            None,
            "stale",
        )
    for healthy, value in ((False, 20), (True, 19), (True, None)):
        m = HeatHistory()
        m.feedback(None, 1200, 20, 1200, 300, True, 20, 0)
        m.feedback(1200, 1200, 20, 1260, 300, healthy, value, 0)
        assert m.feedback(1200, 1500, 20, 1500, 300, True, 20, 0, 1450)[0] is None


def test_receiver_report_requires_same_device_and_live_state(monkeypatch):
    from types import SimpleNamespace as NS
    from homeassistant.helpers import entity_registry as er
    from custom_components.pumpsteer.sensor import _receiver_report

    entries = {"number.out": NS(device_id="a"), "sensor.probe": NS(device_id="b")}
    monkeypatch.setattr(er, "async_get", lambda hass: NS(async_get=entries.get))
    state = NS(attributes={}, state="-4", last_reported=NS(timestamp=lambda: 1450))
    hass = NS(states=NS(get=lambda key: state))

    def read():
        return _receiver_report(hass, "number.out", "sensor.probe")

    assert read() is None
    entries["sensor.probe"].device_id = "a"
    assert read() == 1450
    state.attributes["restored"] = True
    assert read() is None
    state.attributes.clear()
    state.state = "unavailable"
    assert read() is None


def test_control_echo_is_independent_current_and_device_bound(monkeypatch):
    from types import SimpleNamespace as NS
    from homeassistant.helpers import entity_registry as er
    from custom_components.pumpsteer.sensor import _control_echo

    actuator = "number.receiver"
    outdoor = "sensor.ohmonwifig2_123_outdoor_temperature"
    echo = "sensor.ohmonwifig2_123_temperature"
    entries = {key: NS(device_id="g2") for key in (actuator, outdoor, echo)}
    monkeypatch.setattr(er, "async_get", lambda hass: NS(async_get=entries.get))
    state = NS(
        attributes={"unit_of_measurement": "°C"},
        state="20",
        last_reported=NS(timestamp=lambda: 4900),
    )
    hass = NS(states=NS(get={echo: state}.get))

    def read(stamp=100):
        return _control_echo(hass, actuator, outdoor, 20, stamp, 5000)

    assert read() == 4900
    assert read(4950) == 4950
    for key in entries:
        entries[key].device_id = "other"
        assert read() == 100
        entries[key].device_id = "g2"
    state.attributes["restored"] = True
    assert read() == 100
    state.attributes.pop("restored")
    state.attributes["unit_of_measurement"] = "°F"
    assert read() == 100
    state.attributes["unit_of_measurement"] = "°C"
    state.state = "18"
    assert read() is None
    state.state = "20"
    for when in (4100, 5001):
        state.last_reported = NS(timestamp=lambda when=when: when)
        assert read() == 100


def test_fresh_companion_reports_support_a_full_interval(monkeypatch):
    from types import SimpleNamespace as NS
    from homeassistant.helpers import entity_registry as er
    from custom_components.pumpsteer.sensor import _control_echo

    monkeypatch.setattr(
        er, "async_get", lambda hass: NS(async_get=lambda key: NS(device_id="g2"))
    )
    model = HeatHistory()
    sent = None
    for t in range(5000, 5901, 60):
        before = sent
        if (t - 5000) % 300 == 0:
            sent = t
        state = NS(
            attributes={"unit_of_measurement": "°C"},
            state="20",
            last_reported=NS(timestamp=lambda t=t: t - (t - 5000) % 600),
        )
        stamp = _control_echo(
            NS(states=NS(get=lambda key, state=state: state)),
            "number.receiver",
            "sensor.ohmonwifig2_123_outdoor_temperature",
            20,
            0,
            t,
        )
        val, reason = model.feedback(before, sent, 20, t, 300, True, 20, stamp)
        report = model.update(t, 23.6, 23, -4, val, "braking", reason)
    assert report["count"] == report["pauses"] == 1


def test_held_echo_keeps_real_timestamp_without_crossing_command_changes(monkeypatch):
    from types import SimpleNamespace as NS
    from homeassistant.helpers import entity_registry as er
    from custom_components.pumpsteer.sensor import _control_echo

    monkeypatch.setattr(
        er, "async_get", lambda hass: NS(async_get=lambda key: NS(device_id="g2"))
    )
    state = NS(
        attributes={"unit_of_measurement": "°C"},
        state="20",
        last_reported=NS(timestamp=lambda: 4000),
    )
    model = HeatHistory()
    assert not model.confirmed_before(None, 4000, 20)
    model.feedback(None, 4000, 20, 4000, 300, True, 20, 4000)
    assert model.confirmed_before(4000, 4000, 10)
    assert not model.confirmed_before(4000, 4300, 19)
    assert not model.confirmed_before(4000, 4900, 20)
    assert not model.confirmed_before(3900, 4000, 20)

    def echo(now, held):
        return _control_echo(
            NS(states=NS(get=lambda key: state)),
            "number.receiver",
            "sensor.ohmonwifig2_123_outdoor_temperature",
            20,
            100,
            now,
            held=held,
        )

    for t in range(4300, 7600, 300):
        held = model.confirmed_before(t - 300, t, 20)
        assert held and echo(t, held) == 4000
        assert model.feedback(t - 300, t, 20, t, 300, True, 20, echo(t, held))[0] == 20
    assert echo(7500, False) == 100
    state.state = "18"
    assert echo(7500, True) is None
    state.state = "20"
    assert echo(7600, True) == 100
    assert model.feedback(7300, 7600, 20, 7600, 300, True, 20, echo(7600, True)) == (
        None,
        "stale",
    )
    assert not model.confirmed_before(7600, 7600, 20)
