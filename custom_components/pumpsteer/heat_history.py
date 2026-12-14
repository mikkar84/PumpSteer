"""Passive room response and paired, out-of-sample forecast evaluation."""

from math import isfinite
from statistics import mean

DAY = 86400
HOURS = (1, 3, 6)
MODES = (
    "normal",
    "preheating",
    "braking",
    "brake_hold",
    "pre_braking",
    "precool",
    "holiday",
    "summer_mode",
)


def valid(x):
    return type(x) in (int, float) and abs(x) < 1e9 * 10 and isfinite(x)


class HeatHistory:
    """Never supply a setpoint or change controller state."""

    def __init__(self, reset=None):
        self.reset = reset
        self.theta = [0.0] * 4
        self.matrix = [[100.0 * int(i == j) for j in range(4)] for i in range(4)]
        self.count = self.pauses = 0
        self.samples = []
        self.scores = []
        self.command = self.candidate = None
        self.anchor = self.last = None
        self.pending = {}

    def interrupt(self):
        self.command = self.candidate = None
        self.anchor = self.last = None
        self.pending.clear()

    def snapshot(self, key):
        return dict(
            version=1,
            key=list(key),
            reset=self.reset,
            theta=self.theta,
            matrix=self.matrix,
            count=self.count,
            pauses=self.pauses,
            samples=self.samples,
            scores=self.scores,
        )

    def restore(self, data, key, now):
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or data.get("key") != list(key)
        ):
            return
        try:
            n, p = data["count"], data["pauses"]
            rows = [data["theta"], *data["matrix"]]
            if (
                type(n) is not int
                or type(p) is not int
                or not 0 <= p <= n < 10000000
                or len(rows) != 5
                or any(
                    len(r) != 4 or not all(valid(x) and abs(x) < 1e7 for x in r)
                    for r in rows
                )
            ):
                return
            for name, size, limit in (("samples", 4, 310), ("scores", 5, 1020)):
                values = data[name]
                if (
                    not isinstance(values, list)
                    or len(values) > limit
                    or any(
                        len(r) != size or not all(valid(x) for x in r) or r[0] > now
                        for r in values
                    )
                ):
                    return
            if any(r[1] not in HOURS for r in data["scores"]) or any(
                not 0 < r[1] <= 900 for r in data["samples"]
            ):
                return
            self.count, self.pauses = n, p
            self.theta, self.matrix = rows[0], rows[1:]
            self.samples, self.scores = data["samples"], data["scores"]
            self.reset = (
                data.get("reset") if isinstance(data.get("reset"), str) else None
            )
        except (KeyError, TypeError, ValueError):
            return

    def rate(self, x):
        return sum(a * b for a, b in zip(self.theta, x))

    def train(self, x, y, pause):
        # Recursive least squares, with a slow decay of old evidence.
        v = [sum(a * b for a, b in zip(row, x)) for row in self.matrix]
        den = 0.995 + sum(a * b for a, b in zip(v, x))
        if den <= 0 or abs(y) >= 4:
            return
        error = y - self.rate(x)
        theta = [t + a * error / den for t, a in zip(self.theta, v)]
        matrix = [
            [(b - a * c / den) / 0.995 for b, c in zip(row, v)]
            for row, a in zip(self.matrix, v)
        ]
        if all(valid(z) and abs(z) < 1e7 for r in [theta, *matrix] for z in r):
            self.theta, self.matrix = theta, matrix
            self.count += 1
            self.pauses += int(pause)

    def confirmed_before(self, before, sent, proposed):
        """Check continuity of an acknowledged write for passive feedback."""
        if not self.command or not self.command[2] or self.command[0] != before:
            return False
        return sent == before or (
            valid(sent)
            and valid(before)
            and 0 < sent - before < 900
            and valid(proposed)
            and self.command[1] == round(proposed * 2) / 2
        )

    def feedback(
        self,
        before,
        sent,
        proposed,
        now,
        interval,
        healthy,
        value,
        reported,
        device_report=None,
    ):
        """Check feedback against the last dispatched command, never a queued PI value."""
        if not healthy:
            self.command = None
            return None, "guard"
        if sent is None or not 0 <= now - sent < 900:
            self.command = None
            return None, "dispatch"
        if before != sent:
            expected = round(proposed * 2) / 2
            # Repeated successful keepalives may leave the HA number unchanged.
            held = (
                self.command is not None
                and self.command[1] == expected
                and self.command[2]
                and self.command[0] == before
                and 0 < sent - before < 900
            )
            # A restart or missing echo may have cleared the held flag.
            # Require two matching dispatches and an independent report from
            # this receiver since the first one. Never renew the echo's age.
            if (
                not held
                and self.command == (before, expected, False)
                and before is not None
                and 0 < sent - before < 900
                and valid(device_report)
                and before < device_report <= now
                and now - device_report < 900
                and valid(value)
                and abs(value - expected) <= 0.11
                and valid(reported)
                and 900 <= now - reported < 3600
                and self.candidate == (before, expected, reported)
            ):
                held = True
            self.candidate = None
            self.command = (sent, expected, held)
        elif now - sent >= interval:
            self.command = None
            return None, "dispatch"
        if not self.command or self.command[0] != sent:
            return None, "dispatch"
        _, expected, held = self.command
        if (
            not valid(value)
            or reported is None
            or not 0 <= now - reported < (3600 if held else 900)
        ):
            match = (
                valid(value)
                and abs(value - expected) <= 0.11
                and valid(reported)
                and 900 <= now - reported < 3600
            )
            if before != sent or not match:
                self.candidate = (sent, expected, reported) if match else None
            self.command = (sent, expected, False)
            return None, "stale"
        self.candidate = None
        if abs(value - expected) > 0.11:
            self.command = (sent, expected, False)
            return (
                None,
                "pending" if reported < sent and now - sent < 120 else "mismatch",
            )
        self.command = (sent, expected, True)
        return value, "held" if now - reported >= 900 else "matched"

    def update(self, t, room, target, out, control, mode, reason="unavailable"):
        if not all(map(valid, (room, target, out, t))) or mode not in MODES:
            self.interrupt()
            return {}
        if self.last and not 0 < t - self.last[0] <= 900:
            self.interrupt()
        if self.last:
            start, temp, goal = self.last
            if t - start >= 300:
                self.samples.append([t, t - start, temp, goal])
                self.last = None
        self.last = self.last or (t, room, target)
        self.samples = [r for r in self.samples if t - DAY < r[0] <= t][-310:]
        self.scores = [r for r in self.scores if t - 14 * DAY < r[0] <= t][-1020:]
        for h, (due, pred, base) in list(self.pending.items()):
            if t >= due:
                if t - due <= 600:
                    self.scores.append([t, h, pred, room, base])
                del self.pending[h]
        pause = valid(control) and abs(control - 20) <= 0.11
        active = (
            valid(control)
            and out < 17
            and (pause or control < 17)
            and mode != "summer_mode"
        )
        result = dict(
            mode=MODES.index(mode), room=room, target=target, active=int(active)
        )
        result["feedback"] = reason if control is None or active else "summer"
        if not active:
            # One asynchronous HA echo may arrive after the write. Never
            # score a training point on that cycle or bridge a regime change.
            if not (
                reason == "pending"
                and self.anchor
                and self.command
                and self.anchor[3] == (mode, abs(self.command[1] - 20) <= 0.11)
                and abs(t - self.command[0]) <= 120
                and out < 17
                and (self.command[1] < 17 or self.anchor[3][1])
            ):
                self.anchor = None
        else:
            x = [1, (out - room) / 20, (out - control) / 4, int(pause)]
            if self.anchor:
                start, temp, old, kind = self.anchor
                dt = t - start
                if kind != (mode, pause) or dt > 1440:
                    self.anchor = None
                elif dt >= 900:
                    self.train(old, (room - temp) * 3600 / dt, pause)
                    self.anchor = None
            self.anchor = self.anchor or (t, room, x, (mode, pause))
            rate = self.rate(x)
            if (
                self.count >= 96
                and (self.pauses >= 12 if pause else self.count - self.pauses >= 12)
                and abs(rate) < 4
            ):
                for h in HOURS:
                    pred = round(room + h * rate, 3)
                    if 5 <= pred <= 35:
                        self.pending.setdefault(h, (t + h * 3600, pred, room))
        result["interval_seconds"] = int(t - self.anchor[0]) if self.anchor else 0
        result.update(count=self.count, pauses=self.pauses)
        widths = [min(d, end - t + DAY) for end, d, _, _ in self.samples]
        result["minutes"] = round(sum(widths) / 60, 1)
        result["inside"] = round(
            sum(w for w, (_, _, a, b) in zip(widths, self.samples) if abs(a - b) <= 0.5)
            / 60,
            1,
        )
        result["low"] = min([room] + [r[2] for r in self.samples])
        for h in HOURS:
            rows = [r for r in self.scores if r[1] == h]
            if rows:
                result[f"pred{h}"], result[f"actual{h}"] = rows[-1][2:4]
            if h in self.pending:
                result[f"next{h}"] = self.pending[h][1]
            for label, week in (("now", 0), ("prev", 1)):
                subset = [
                    r for r in rows if week * 7 * DAY <= t - r[0] < (week + 1) * 7 * DAY
                ]
                result[f"{label}n{h}"] = len(subset)
                if subset:
                    result[f"{label}{h}"] = round(
                        mean(abs(r[2] - r[3]) for r in subset), 3
                    )
                    if not week:
                        result[f"base{h}"] = round(
                            mean(abs(r[4] - r[3]) for r in subset), 3
                        )
        return result
