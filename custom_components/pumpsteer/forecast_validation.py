"""Independent one-step thermal validation, never used for actuator control."""

from math import exp, isfinite
from statistics import median
from collections import deque


class ForecastValidation:
    """Learn only from explicitly qualified space-heating intervals."""

    def __init__(self):
        self.rates = deque(maxlen=120)
        self.errors = deque(maxlen=120)

    def observe(self, indoor, actual, outdoor, k, hours, space_heat):
        if space_heat is not True:
            return
        if not all(isfinite(x) for x in (indoor, actual, outdoor, k, hours)):
            return
        if not 0 < k <= 0.5 or not 0.25 <= hours <= 1:
            return
        decay = exp(-k * hours)
        passive = outdoor + (indoor - outdoor) * decay
        gain = (1 - decay) / k
        if len(self.rates) >= 10:
            predicted = passive + median(self.rates) * gain
            self.errors.append(abs(actual - predicted))
        rate = (actual - passive) / gain
        if 0 < rate <= 5:
            self.rates.append(rate)

    def diagnostics(self):
        return {
            "heat_rate": median(self.rates) if len(self.rates) >= 10 else None,
            "calibration_samples": len(self.rates),
            "validation_samples": len(self.errors),
            "validation_mae_c": (
                sum(self.errors) / len(self.errors) if self.errors else None
            ),
        }
