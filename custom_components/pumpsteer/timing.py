"""Elapsed time for control and observation intervals."""

from datetime import datetime, timezone


def elapsed_seconds(now: datetime, previous: datetime) -> float:
    """Subtract instants, preserving naive test clocks and rejecting mixed clocks."""
    if now.utcoffset() is not None and previous.utcoffset() is not None:
        # Same-zone subtraction otherwise ignores offset changes and fold.
        now = now.astimezone(timezone.utc)
        previous = previous.astimezone(timezone.utc)
    return (now - previous).total_seconds()
