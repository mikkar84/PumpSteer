"""Conservative whole-home power signature detector, observation only.

Requires an explicitly measured compressor power step. Whole-home power
cannot distinguish space heating from domestic hot water.
"""

from collections import deque
from math import isfinite
from statistics import median


class PowerSignature:
    """Detect sustained matching edges without treating other loads as heat."""

    def __init__(self, step_w: float, tolerance_w: float = 250.0):
        if (
            not isfinite(step_w)
            or not isfinite(tolerance_w)
            or not 0 < tolerance_w < step_w
        ):
            raise ValueError("Invalid compressor signature")
        self.step_w = step_w
        self.tolerance_w = tolerance_w
        self.samples = deque(maxlen=3)
        self.baseline = None
        self.state = None
        self.last_time = None
        self.pending = None
        self.starts = 0
        self.completed_runs = 0
        self.run_seconds = 0.0
        self.started_at = None

    def observe(self, timestamp: float, watts: float) -> None:
        if not isfinite(timestamp) or not isfinite(watts) or watts < 0:
            self.invalidate()
            return
        if self.last_time is not None:
            gap = timestamp - self.last_time
            if gap <= 0:
                return
            if gap > 30:
                self.invalidate()
        self.last_time = timestamp
        self.samples.append(watts)
        if len(self.samples) < 3:
            return
        level = median(self.samples)
        if self.baseline is None:
            self.baseline = level
            return
        delta = level - self.baseline
        if abs(delta) < self.tolerance_w:
            self.pending = None
            return
        direction = 1 if delta > 0 else -1
        if abs(abs(delta) - self.step_w) > self.tolerance_w:
            self.invalidate()
            return
        if self.pending is None or self.pending[0] != direction:
            self.pending = (direction, timestamp)
            return
        if timestamp - self.pending[1] < 15:
            return
        edge_time = self.pending[1]
        self.baseline = level
        self.pending = None
        if direction == 1 and self.state is not True:
            self.state = True
            self.starts += 1
            self.started_at = edge_time
        elif direction == -1 and self.state is True:
            self.state = False
            if self.started_at is not None:
                self.run_seconds += edge_time - self.started_at
                self.completed_runs += 1
            self.started_at = None
        else:
            self.state = None
            self.started_at = None

    def invalidate(self) -> None:
        self.samples.clear()
        self.baseline = None
        self.state = None
        self.pending = None
        self.started_at = None
        self.last_time = None

    def diagnostics(self) -> dict:
        return {
            "estimated_compressor_on": self.state,
            "detected_starts": self.starts,
            "completed_runs": self.completed_runs,
            "mean_run_minutes": (
                round(self.run_seconds / self.completed_runs / 60, 2)
                if self.completed_runs
                else None
            ),
            "heating_mode": "unknown",
        }
