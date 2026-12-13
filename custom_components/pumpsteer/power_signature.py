"""Conservative whole-home power signature detector, observation only.

Zero step enables passive discovery only. Whole-home power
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
            or tolerance_w <= 0
            or (step_w != 0 and tolerance_w >= step_w)
        ):
            raise ValueError("Invalid compressor signature")
        self.step_w = step_w
        self.tolerance_w = tolerance_w
        # No more than one confirmed transition per 15 seconds.
        self.events = deque(maxlen=6000)
        self.coverage = deque(maxlen=6000)
        self.segment_start = None
        self.candidates = deque(maxlen=32)
        self.rise = None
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
        if self.segment_start is None:
            self.segment_start = timestamp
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
        if self.step_w == 0:
            self._discover(timestamp, level, delta)
            return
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
            self.events.append((edge_time, None))
            self.starts += 1
            self.started_at = edge_time
        elif direction == -1 and self.state is True:
            self.state = False
            if self.started_at is not None:
                self.events.append((edge_time, self.started_at))
                self.run_seconds += edge_time - self.started_at
                self.completed_runs += 1
            self.started_at = None
        else:
            self.state = None
            self.started_at = None

    def _discover(self, timestamp, level, delta):
        """Look for sustained matched edges without assigning them to a device."""
        if self.pending is None or abs(self.pending[0] - delta) > 100:
            self.pending = (delta, timestamp)
            return
        if timestamp - self.pending[1] < 15:
            return
        edge = self.pending[1]
        self.pending = None
        self.baseline = level
        if delta > 0:
            self.rise = (
                (delta, edge) if 250 < delta <= 10000 and self.rise is None else None
            )
            return
        if self.rise:
            step, start = self.rise
            if 180 <= edge - start <= 14400 and abs(step + delta) <= min(
                250, step * 0.1
            ):
                self.candidates.append((edge, step))
        self.rise = None

    def invalidate(self) -> None:
        if self.segment_start is not None and self.last_time > self.segment_start:
            self.coverage.append((self.segment_start, self.last_time))
        self.segment_start = None
        self.rise = None
        self.samples.clear()
        self.baseline = None
        self.state = None
        self.pending = None
        self.started_at = None
        self.last_time = None

    def diagnostics(self, now=None) -> dict:
        if now is None:
            now = self.last_time or 0
        cutoff = now - 86400
        starts = sum(
            cutoff < end <= now and start is None for end, start in self.events
        )
        runs = [
            (end, start)
            for end, start in self.events
            if start is not None and cutoff < end <= now
        ]
        seconds = sum(end - max(cutoff, start) for end, start in runs)
        if self.started_at is not None:
            seconds += max(0, min(self.last_time, now) - max(self.started_at, cutoff))
        segments = list(self.coverage)
        if self.segment_start is not None:
            segments.append((self.segment_start, self.last_time))
        covered = sum(
            max(0, min(now, end) - max(start, cutoff)) for start, end in segments
        )
        values = [v for t, v in self.candidates if cutoff < t <= now]
        mid = median(values) if values else 0
        cluster = [v for v in values if abs(v - mid) <= min(250, 0.1 * mid)]
        suggested = None
        if len(cluster) >= 3 and len(cluster) >= 0.75 * len(values):
            suggested = max(300, round(median(cluster) / 50) * 50)
        # Coverage reflects sample availability, never device identity.
        observed = bool(self.step_w and covered)
        return {
            "coverage_percent_24h": round(100 * covered / 86400, 1),
            "discovery": self.step_w == 0,
            "suggested_step_w": suggested,
            "candidate_pairs": len(values),
            "coverage_hours_24h": round(covered / 3600, 2),
            "starts_24h": starts if observed else None,
            "runs_24h": len(runs) if observed else None,
            "runtime_minutes_24h": round(seconds / 60, 1) if observed else None,
            "mean_run_minutes_24h": round(
                sum(end - start for end, start in runs) / len(runs) / 60, 1
            )
            if runs
            else None,
            "estimated_kwh_24h": round(seconds * self.step_w / 3600000, 2)
            if observed
            else None,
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
