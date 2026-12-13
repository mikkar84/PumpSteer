"""Experimental economic MPC: no actuator access, normalized heat input.

The one-state RC model uses an assumed heat input rate until independently
calibrated. Objective values are proxies, never SEK or measured savings.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class Step:
    price: float  # SEK/kWh, same source and tariff basis for all steps
    outdoor: float
    hours: float


def forecast_steps(price_plan, interval_minutes, now, outdoor, weather_by_hour):
    """Align consecutive UTC price slots with hourly weather from now onward."""
    cursor = now.astimezone(timezone.utc)
    current_hour = cursor.replace(minute=0, second=0, microsecond=0)
    steps = []
    for item in price_plan:
        start = datetime.fromisoformat(item["start"]).astimezone(timezone.utc)
        end = start + timedelta(minutes=interval_minutes)
        if not start <= cursor < end or (steps and start != cursor):
            break
        hour = start.replace(minute=0, second=0, microsecond=0)
        temperature = weather_by_hour.get(hour)
        if temperature is None and hour == current_hour:
            temperature = outdoor
        if temperature is None:
            break
        steps.append(
            Step(item["price"], temperature, (end - cursor).total_seconds() / 3600)
        )
        cursor = end
    return steps


def plan(
    indoor: float,
    target: float,
    steps: list[Step],
    cooling_k: float,
    aggressiveness: int,
    heat_rate: float = 1.5,
    *,
    on_off: bool = False,
    minimum_run_hours: float = 0.5,
) -> dict:
    """Finite-horizon dynamic programming over temperature and heat fractions.

    Quantize only the state lookup, not the physical transition. Retain the
    continuous predicted temperature. Input levels model hypothetical heat
    over a slot, not compressor commands. A terminal penalty discourages
    borrowing heat from beyond the forecast horizon.
    """
    if aggressiveness == 0:
        return {"status": "disabled"}
    if (
        not 1 <= aggressiveness <= 5
        or not all(math.isfinite(x) for x in (indoor, target, cooling_k, heat_rate))
        or not 0 < cooling_k <= 0.5
        or not 0 < heat_rate <= 5
        or not math.isfinite(minimum_run_hours)
        or not 0 <= minimum_run_hours <= 2
        or not 2 <= len(steps) <= 100
        or any(
            not all(math.isfinite(x) for x in (s.price, s.outdoor, s.hours))
            or not 0 < s.hours <= 1
            for s in steps
        )
    ):
        return {"status": "invalid_inputs"}
    floor, ceiling = target - 0.5, target + 0.5
    if not floor <= indoor <= ceiling:
        return {"status": "outside_comfort_band"}
    # Fixed comfort limits; higher aggression lowers the comfort penalty.
    comfort_weight = (0, 4.0, 2.0, 1.0, 0.5, 0.25)[aggressiveness]
    # No assumed tariff adder: the input price basis is explicitly spot/source.
    states = {(round(indoor * 100), -1, 0): (0.0, indoor, [], [], 0.0)}
    for s in steps:
        next_states = {}

        fractions = (0.0, 1.0) if on_off else (0.0, 0.25, 0.5, 0.75, 1.0)
        for cost, temp, actions, temps, run in states.values():
            for fraction in fractions:
                switched = bool(actions and actions[-1] != fraction)
                if on_off and switched and run + 1e-8 < minimum_run_hours:
                    continue
                prior_run = 0.0 if switched else run
                new_run = min(minimum_run_hours, s.hours + prior_run)
                new = predict_temperature(
                    temp, s.outdoor, cooling_k, heat_rate, fraction, s.hours
                )
                if not floor <= new <= ceiling:
                    continue
                # Penalize temperature deviation and marginal energy proxy.
                penalty = (
                    comfort_weight * ((temp - target) ** 2 + (new - target) ** 2) / 2
                )
                score = cost + s.hours * (s.price * fraction + penalty)
                key = (
                    round(new * 100),
                    fraction if on_off else -1,
                    round(new_run * 3600) if on_off else 0,
                )
                if key not in next_states or score < next_states[key][0]:
                    next_states[key] = (
                        score,
                        new,
                        actions + [fraction],
                        temps + [new],
                        new_run,
                    )
        if not next_states:
            return {"status": "no_feasible_plan"}
        states = next_states
    # Require recovery to at least the initial state or target (within 0.1 C).
    terminal = min(indoor, target) - 0.1
    feasible = [
        v
        for v in states.values()
        if v[1] >= terminal and (not on_off or v[4] + 1e-8 >= minimum_run_hours)
    ]
    if not feasible:
        return {"status": "no_terminal_recovery"}
    score, _, actions, temps, _ = min(
        feasible, key=lambda v: v[0] + 4 * (v[1] - target) ** 2
    )
    return {
        "status": "observation",
        "model": "uncalibrated_heat_rate",
        "first_heat_fraction": actions[0],
        "first_temperature": round(temps[0], 3),
        "minimum_temperature": round(min([indoor] + temps), 3),
        "maximum_temperature": round(max([indoor] + temps), 3),
        "horizon_hours": round(sum(s.hours for s in steps), 3),
        "heat_rate_assumption": heat_rate,
        "cooling_k": cooling_k,
        "heat_fractions": actions,
        "slot_hours": [s.hours for s in steps],
        "prices": [s.price for s in steps],
        "outdoor_temperatures": [s.outdoor for s in steps],
        "initial_temperature": indoor,
        "target_temperature": target,
        "strategy": "on_off" if on_off else "modulating",
        "minimum_run_minutes": minimum_run_hours * 60 if on_off else None,
        "temperatures": [round(t, 3) for t in temps],
    }


def predict_temperature(
    indoor: float,
    outdoor: float,
    cooling_k: float,
    heat_rate: float,
    heat_fraction: float,
    hours: float,
) -> float:
    """Predict temperature for a known, externally observed heat fraction."""
    gain = -math.expm1(-cooling_k * hours) / cooling_k
    return indoor + ((outdoor - indoor) * cooling_k + heat_rate * heat_fraction) * gain
