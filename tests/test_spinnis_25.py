"""Regression tests for Spinnis 2.5.0."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from test_brake_provenance import _cycle, _sensor

from custom_components.pumpsteer.forecast_validation import (
    ForecastValidation,
    PlanComparison,
)
from custom_components.pumpsteer.power_signature import PowerSignature
from custom_components.pumpsteer.savings import SavingsEstimator, SavingsSample


def pattern(detector, steps):
    for i, step in enumerate(steps):
        for t in range(0, 300, 5):
            detector.observe(i * 300 + t, 500 + (step if 30 <= t < 240 else 0))


@pytest.mark.parametrize(
    "steps,expected",
    [
        ([2200, 2190], None),
        ([2180, 2220, 2200], 2200),
        ([1200, 2200, 3000], None),
        ([2200, 2200, 2200, 3500], 2200),
        ([2200, 2200, 3500, 3500], None),
    ],
)
def test_discovery_only(steps, expected):
    d = PowerSignature(0)
    pattern(d, steps)
    stats = d.diagnostics()
    assert stats["suggested_step_w"] == expected
    assert stats["starts_24h"] is None
    assert stats["estimated_compressor_on"] is None
    assert d.diagnostics(90000)["suggested_step_w"] is None


def test_window_clips_overlap_and_expires():
    d = PowerSignature(2000)
    pattern(d, [2000, 2000])
    stats = d.diagnostics()
    assert stats["starts_24h"] == stats["runs_24h"] == 2
    assert stats["runtime_minutes_24h"] == 7
    assert stats["estimated_kwh_24h"] == pytest.approx(0.23)
    assert stats["coverage_hours_24h"] == 0.17
    stats = d.diagnostics(86400 + 125)
    assert stats["starts_24h"] == 1
    assert stats["runtime_minutes_24h"] == 5.5
    assert d.diagnostics(88000)["coverage_hours_24h"] == 0


def test_discovery_invalidates_on_gap():
    d = PowerSignature(0)
    for i in range(3):
        for t in [*range(0, 80, 5), *range(210, 280, 5)]:
            d.observe(i * 300 + t, 500 + (2200 if 30 <= t < 240 else 0))
    assert d.diagnostics()["candidate_pairs"] == 0


def test_calibration_restart_and_source_change(monkeypatch):
    sensor, _ = _sensor()
    sensor._config_entry.options["space_heating_entity"] = "binary_sensor.heat"
    sensor._forecast_sources = sensor._source_key(sensor._cfg())
    sensor._forecast_validation.rates.extend([1.2] * 10)
    sensor._forecast_validation.errors.append(0.1)
    restore_module = __import__(
        "homeassistant.helpers.restore_state", fromlist=["ExtraStoredData"]
    )
    monkeypatch.setattr(restore_module, "ExtraStoredData", object, raising=False)
    saved = json.loads(json.dumps(sensor.extra_restore_state_data.as_dict()))

    async def extra():
        return SimpleNamespace(as_dict=lambda: saved)

    for entity, expected in [
        ("binary_sensor.heat", 1.2),
        ("binary_sensor.other", None),
    ]:
        other, _ = _sensor()
        other._config_entry.options["space_heating_entity"] = entity
        monkeypatch.setattr(other, "async_get_last_extra_data", extra, raising=False)
        asyncio.run(other.async_added_to_hass())
        assert other._forecast_validation.diagnostics()["heat_rate"] == expected
        assert other._forecast_anchor is None


@pytest.mark.parametrize("bad", [[float("nan")], [True], [6], [1] * 121, None])
def test_bad_restore_ignored(bad):
    f = ForecastValidation()
    f.restore({"sources": ["a"], "rates": bad, "errors": []}, ("a",))
    assert not f.rates


@pytest.mark.parametrize(
    "threshold,unit,blocked",
    [
        (0, "SEK/kWh", False),
        (9, "SEK/kWh", False),
        (9.01, "SEK/kWh", True),
        (10, "EUR/kWh", False),
    ],
)
def test_spread_control(monkeypatch, threshold, unit, blocked):
    sensor, states = _sensor()
    states["sensor.price"].attributes["unit_of_measurement"] = unit
    sensor._config_entry.options["minimum_spread_sek"] = threshold
    result = _cycle(sensor, monkeypatch, 15)
    assert result["spread_blocked"] is blocked
    assert result["mode"] == ("normal" if blocked else "braking")
    assert result["price_plan"][0]["category"] == "expensive"


def test_first_slot_is_frozen_and_interruptions_discarded():
    c = PlanComparison()
    plan = dict(
        status="observation",
        slot_hours=[0.25],
        first_temperature=21.3,
        target_temperature=21,
    )
    c.update(0, 21, plan, True)
    plan["first_temperature"] = 22
    for t in range(60, 901, 60):
        c.update(t, 21.1, plan, True)
    assert c.diagnostics()["mae_c"] == pytest.approx(0.2)
    c.update(960, 21, plan, False)
    assert c.pending is None
    c.update(1020, 21, plan, True)
    c.update(1920, 21, plan, True)
    assert c.diagnostics()["samples"] == 1


@pytest.mark.parametrize("offset,sign", [(40, 1), (-40, -1)])
def test_shift_estimate_limited_by_entered_step(offset, sign):
    est = SavingsEstimator()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for t in [0, 60]:
        est.update(SavingsSample(now + timedelta(seconds=t), offset, 2, 1, 0.1, 1800))
    assert est.total == pytest.approx(sign * 0.03)
