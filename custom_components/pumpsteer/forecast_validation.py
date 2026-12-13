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

    def snapshot(self, sources):
        return {
            "sources": list(sources),
            "rates": list(self.rates),
            "errors": list(self.errors),
        }

    def restore(self, data, sources):
        """Restore bounded history only for an identical measurement setup."""
        if not isinstance(data, dict) or data.get("sources") != list(sources):
            return
        rates, errors = data.get("rates"), data.get("errors")
        for seq, low, high in ((rates, 0, 5), (errors, -100, 100)):
            if (
                not isinstance(seq, list)
                or len(seq) > 120
                or any(type(v) not in (int, float) or not low < v <= high for v in seq)
            ):
                return
        if errors and len(rates) < 10:
            return
        self.rates = deque(rates, maxlen=120)
        self.errors = deque(errors, maxlen=120)


class PlanComparison:
    """Compare frozen first-slot forecasts with observed PI temperatures."""

    def __init__(self):
        self.pending = None
        self.samples = deque(maxlen=120)

    def update(self, stamp, indoor, plan, pure_pi):
        if not pure_pi or indoor is None or not isfinite(indoor):
            self.pending = None
            return
        if self.pending:
            last, due, predicted, target = self.pending
            if (
                not 0 < stamp - last <= 180
                or plan.get("target_temperature", target) != target
            ):
                self.pending = None
            elif stamp < due:
                self.pending = (stamp, due, predicted, target)
                return
            else:
                if stamp - due <= 90:
                    self.samples.append((predicted, indoor))
                self.pending = None
        if plan.get("status") == "observation":
            seconds = plan["slot_hours"][0] * 3600
            if seconds >= 600:
                self.pending = (
                    stamp,
                    stamp + seconds,
                    plan["first_temperature"],
                    plan["target_temperature"],
                )

    def diagnostics(self):
        return {
            "samples": len(self.samples),
            "mae_c": sum(abs(p - a) for p, a in self.samples) / len(self.samples)
            if self.samples
            else None,
            "last_predicted_c": self.samples[-1][0] if self.samples else None,
            "last_actual_c": self.samples[-1][1] if self.samples else None,
        }
