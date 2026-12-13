from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_safe_mode_output import setup_sensor  # noqa: F401

from custom_components.pumpsteer.empc import predict_temperature
from custom_components.pumpsteer.forecast_validation import ForecastValidation


def test_score_before_learning_and_bound_history():
    model = ForecastValidation()
    actual = predict_temperature(20, 0, 0.02, 2, 1, 0.5)
    for _ in range(10):
        model.observe(20, actual, 0, 0.02, 0.5, True)
    assert model.diagnostics()["heat_rate"] == pytest.approx(2)
    assert model.diagnostics()["validation_samples"] == 0
    model.observe(20, actual - 0.2, 0, 0.02, 0.5, True)
    assert model.diagnostics()["validation_mae_c"] == pytest.approx(0.2)
    assert model.diagnostics()["validation_bias_c"] == pytest.approx(-0.2)
    for _ in range(130):
        model.observe(20, actual, 0, 0.02, 0.5, True)
    assert len(model.errors) == len(model.rates) == 120


@pytest.mark.parametrize(
    "actual,k,h,heat",
    [
        (None, 0.02, 0.5, True),
        (21, 0, 0.5, True),
        (21, 0.02, 2, True),
        (21, 0.02, 0.5, False),
        (float("nan"), 0.02, 0.5, True),
        (26, 0.02, 0.5, True),
    ],
)
def test_reject_invalid_samples(actual, k, h, heat):
    model = ForecastValidation()
    model.observe(20, actual, 0, k, h, heat)
    assert not model.rates


def test_independent_signal_and_strategy(request):
    sensor, states, clock = request.getfixturevalue("setup_sensor")
    sensor._thermal_model = SimpleNamespace(is_valid=True, k=0.02)
    cfg = {"space_heating_entity": "binary_sensor.heat"}
    start = clock[0]
    state = SimpleNamespace(state="on", attributes={}, last_changed=start)
    states["binary_sensor.heat"] = state
    sensor._observe_forecast(start, 20, 0, cfg)
    state.last_changed = start + timedelta(minutes=5)
    sensor._observe_forecast(start + timedelta(minutes=15), 20.2, 0, cfg)
    assert not sensor._forecast_validation.rates
    sensor._observe_forecast(start + timedelta(minutes=30), 20.4, 0, cfg)
    assert len(sensor._forecast_validation.rates) == 1
    cfg["mpc_strategy"] = "modulating"
    sensor._observe_forecast(start + timedelta(minutes=45), 20.6, 0, cfg)
    assert not sensor._forecast_validation.rates
    assert sensor._forecast_anchor is None
    assert not sensor.hass.services.calls


def test_pulse_live_units_and_staleness(request):
    from custom_components.pumpsteer.power_signature import PowerSignature

    sensor, _, clock = request.getfixturevalue("setup_sensor")
    sensor._pulse_detector = PowerSignature(1800)
    for i in range(20):
        state = SimpleNamespace(
            state="0.5" if i < 10 else "2.3",
            attributes={"unit_of_measurement": "kW"},
            last_updated=clock[0] + timedelta(seconds=i * 5),
        )
        sensor._pulse_event(SimpleNamespace(data={"new_state": state}))
    assert sensor._pulse_diagnostics(state.last_updated)["estimated_compressor_on"]
    stale = sensor._pulse_diagnostics(state.last_updated + timedelta(seconds=31))
    assert stale["estimated_compressor_on"] is None
    assert stale["completed_runs"] == 0
    assert not sensor._forecast_validation.rates
    assert not sensor.hass.services.calls


def test_safe_mode_interrupts_heating_calibration(request):
    import asyncio

    sensor, _, clock = request.getfixturevalue("setup_sensor")
    sensor._forecast_anchor = (clock[0].timestamp(), 20, 0, 0.02)
    asyncio.run(sensor._enter_safe_mode("test interruption", None, clock[0]))
    assert sensor._forecast_anchor is None
    assert not sensor.hass.services.calls
