"""Regression cases for Swedish daylight saving time transitions."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from test_ohmigo_keepalive import _FakeHass, _push, setup_push  # noqa: F401

from custom_components.pumpsteer import forecast
from custom_components.pumpsteer.control import PIController
from custom_components.pumpsteer.savings import SavingsEstimator, SavingsSample

STOCKHOLM = ZoneInfo("Europe/Stockholm")


@pytest.fixture(params=[(3, 29), (10, 25)])
def transition(request):
    month, day = request.param
    start = datetime(2026, month, day, 0, 59, tzinfo=timezone.utc)
    return lambda minutes: (start + timedelta(minutes=minutes)).astimezone(STOCKHOLM)


def test_one_real_minute_of_integration(transition):
    pi = PIController()
    pi.restart_clock(transition(0))
    result = pi.compute(21, 20, 0, 3, transition(1), ki=0.1)
    assert result.i_term == pytest.approx(0.1)


def test_output_intervals(transition, request):
    clock, _, entry = request.getfixturevalue("setup_push")
    hass = _FakeHass(21)
    clock[0] = transition(1)
    previous = transition(0)
    _push(hass, entry, previous)
    assert not hass.services.calls
    clock[0] = transition(5)
    _push(hass, entry, previous)
    assert len(hass.services.calls) == 1


def test_savings_elapsed(transition):
    est = SavingsEstimator()
    for minute in [0, 1, 0, 1]:
        est.update(SavingsSample(transition(minute), 1, 2, 1, 1))
    assert est.total == pytest.approx(1 / 60)


def test_local_outlook(monkeypatch):
    monkeypatch.setattr(forecast.dt_util, "DEFAULT_TIME_ZONE", STOCKHOLM, raising=False)
    points = [
        forecast.ForecastPoint(
            datetime(2026, 6, 1, hour, tzinfo=timezone.utc), 1, temp, 0, 0
        )
        for hour, temp in [(5, 18), (21, 4)]
    ]
    result = forecast.analyze_thermal_outlook(points, 17)
    assert result.night_min_temp == 4
    assert result.day_max_temp == 18


@pytest.mark.parametrize("value", ["nan", "-inf", float("inf")])
def test_bad_forecast_numbers(value):
    assert forecast._as_float(value) is None
