from custom_components.pumpsteer.empc import Step, plan


def test_disabled_and_invalid():
    steps = [Step(1.0, 0.0, 1.0)] * 4
    assert plan(22.5, 22.5, steps, 0.03, 0)["status"] == "disabled"
    assert plan(22.5, 22.5, steps, float("nan"), 3)["status"] == "invalid_inputs"


def test_infeasible_without_enough_heat():
    steps = [Step(1.0, -25.0, 1.0)] * 4
    assert plan(22.5, 22.5, steps, 0.1, 3)["status"] == "no_feasible_plan"


def test_price_shift_and_comfort():
    steps = [Step(p, 0.0, 0.25) for p in ([0.1] * 8 + [5.0] * 8 + [0.1] * 8)]
    result = plan(22.5, 22.5, steps, 0.02, 5)
    assert result["status"] == "observation"
    assert 22.0 <= result["minimum_temperature"]
    assert result["maximum_temperature"] <= 23.0
    actions = result["heat_fractions"]
    assert sum(actions[:8]) > sum(actions[8:16])
    assert result["temperatures"][-1] >= 22.4


def test_outside_band():
    steps = [Step(1.0, 0.0, 1.0)] * 4
    assert plan(21.9, 22.5, steps, 0.03, 3)["status"] == "outside_comfort_band"


def test_on_off_dwell_and_chart_data():
    steps = [Step(p, 0.0, 0.25) for p in ([0.1] * 8 + [5.0] * 8 + [0.1] * 8)]
    result = plan(22.5, 22.5, steps, 0.02, 5, on_off=True)
    assert result["status"] == "observation"
    actions = result["heat_fractions"]
    assert set(actions) <= {0.0, 1.0}
    assert result["minimum_run_minutes"] == 30
    assert result["prices"] == [s.price for s in steps]
    assert result["slot_hours"] == [s.hours for s in steps]
    assert result["initial_temperature"] == 22.5
    run = 1
    for previous, current in zip(actions, actions[1:]):
        if previous != current:
            assert run >= 2
            run = 1
        else:
            run += 1
    assert run >= 2
    assert result["minimum_temperature"] >= 22.0
    assert result["maximum_temperature"] <= 23.0


def test_quarter_slots_use_live_weather_only_until_next_hour():
    from datetime import datetime, timedelta, timezone
    from custom_components.pumpsteer.empc import forecast_steps

    start = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
    prices = [
        {"start": (start + timedelta(minutes=15 * i)).isoformat(), "price": i}
        for i in range(12)
    ]
    now = start + timedelta(minutes=6)
    weather = {start + timedelta(hours=1): -5}
    steps = forecast_steps(prices, 15, now, -3, weather)
    assert [s.outdoor for s in steps] == [-3] * 4 + [-5] * 4
    assert steps[0].hours == 0.15
    assert len(forecast_steps(prices[:2] + prices[3:], 15, now, -3, weather)) == 2
    assert not forecast_steps(prices[1:], 15, now, -3, weather)
