"""Experimental economic MPC: no actuator access, normalized heat input.

The one-state RC model uses an assumed heat input rate until independently
calibrated. Objective values are proxies, never SEK or measured savings.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    price: float  # SEK/kWh, same source and tariff basis for all steps
    outdoor: float
    hours: float


def plan(
    indoor: float,
    target: float,
    steps: list[Step],
    cooling_k: float,
    aggressiveness: int,
    heat_rate: float = 1.5,
) -> dict:
    """Finite-horizon dynamic programming over temperature and heat fractions.

    Quantize only the state lookup, not the physical transition. Retain the
    continuous predicted temperature. Three input levels model average heat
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
    # Include illustrative marginal variable network/tax component to avoid
    # treating negative spot prices as negative delivered energy costs.
    # No assumed tariff adder: the input price basis is explicitly spot/source.
    states = {round(indoor * 100): (0.0, indoor, [], [])}
    for s in steps:
        next_states = {}
        decay = math.exp(-cooling_k * s.hours)
        for cost, temp, actions, temps in states.values():
            for fraction in (0.0, 0.25, 0.5, 0.75, 1.0):
                equilibrium = s.outdoor + heat_rate * fraction / cooling_k
                new = equilibrium + (temp - equilibrium) * decay
                if not floor <= new <= ceiling:
                    continue
                # Penalize temperature deviation and marginal energy proxy.
                penalty = comfort_weight * ((temp - target) ** 2 + (new - target) ** 2) / 2
                score = cost + s.hours * (s.price * fraction + penalty)
                key = round(new * 100)
                if key not in next_states or score < next_states[key][0]:
                    next_states[key] = (score, new, actions + [fraction], temps + [new])
        if not next_states:
            return {"status": "no_feasible_plan"}
        states = next_states
    # Require recovery to at least the initial state or target (within 0.1 C).
    terminal = min(indoor, target) - 0.1
    feasible = [v for v in states.values() if v[1] >= terminal]
    if not feasible:
        return {"status": "no_terminal_recovery"}
    score, _, actions, temps = min(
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
        "temperatures": [round(t, 3) for t in temps],
    }
