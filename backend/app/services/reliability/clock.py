"""Injectable clock so retry delays and breaker cool-downs can be tested without sleeping 5-120 s."""
from __future__ import annotations

import datetime as dt
import time


class Clock:
    """Real clock."""

    def now(self) -> dt.datetime:
        return dt.datetime.now(dt.UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class ManualClock(Clock):
    """Deterministic clock: sleep() advances time instantly and records the requested delays."""

    def __init__(self, start: dt.datetime | None = None):
        self._now = start or dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
        self.sleeps: list[float] = []

    def now(self) -> dt.datetime:
        return self._now

    def monotonic(self) -> float:
        return self._now.timestamp()

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self._now += dt.timedelta(seconds=max(seconds, 0))

    def advance(self, seconds: float) -> None:
        self._now += dt.timedelta(seconds=seconds)

    @property
    def total_slept(self) -> float:
        return round(sum(self.sleeps), 3)


_clock: Clock = Clock()


def get_clock() -> Clock:
    return _clock


def set_clock(c: Clock | None) -> None:
    global _clock
    _clock = c or Clock()
