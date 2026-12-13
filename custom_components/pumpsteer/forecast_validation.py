"""Independent one-step thermal validation, never used for actuator control."""

from math import expm1, isfinite
from statistics import median
from collections import deque

from .empc import predict_temperature


class ForecastValidation:
    """Learn only from explicitly qualified space-heating intervals."""

    def __init__(self):
        self.rates = deque(maxlen=120)
        self.errors = deque(maxlen=120)

    def observe(self, indoor, actual, outdoor, k, hours, space_heat):
        if space_heat is not True:
            return
        if not all(
            isinstance(x, (int, float)) and isfinite(x)
            for x in (indoor, actual, outdoor, k, hours)
        ):
            return
        if not 0 < k <= 0.5 or not 0.25 <= hours <= 1:
            return
        gain = -expm1(-k * hours) / k
        passive = indoor + (outdoor - indoor) * k * gain
        if len(self.rates) >= 10:
            predicted = predict_temperature(
                indoor, outdoor, k, median(self.rates), 1, hours
            )
            self.errors.append(actual - predicted)
        rate = (actual - passive) / gain
        if 0 < rate <= 5:
            self.rates.append(rate)

    def diagnostics(self):
        return {
            "heat_rate": median(self.rates) if len(self.rates) >= 10 else None,
            "calibration_samples": len(self.rates),
            "validation_samples": len(self.errors),
            "validation_bias_c": sum(self.errors) / len(self.errors)
            if self.errors
            else None,
            "validation_mae_c": (
                sum(map(abs, self.errors)) / len(self.errors) if self.errors else None
            ),
        }
