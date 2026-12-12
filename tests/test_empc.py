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
