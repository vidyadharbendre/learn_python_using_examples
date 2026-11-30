"""Clocks you can inject, so time-dependent code is testable.

``now()`` is wall-clock time (timezone-aware UTC) for timestamps; ``monotonic()`` is for
measuring durations (it never jumps when the system clock is adjusted). ``FixedClock``
moves only when you call ``advance``.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...
    def monotonic(self) -> float: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()


class FixedClock:
    def __init__(self, start: datetime | None = None) -> None:
        start = start or datetime(2026, 1, 1, tzinfo=UTC)
        if start.tzinfo is None:
            raise ValueError("FixedClock needs a timezone-aware datetime")
        self._now = start
        self._monotonic = 0.0

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float | timedelta) -> None:
        delta = seconds if isinstance(seconds, timedelta) else timedelta(seconds=seconds)
        if delta < timedelta(0):
            raise ValueError("time only moves forward")
        self._now += delta
        self._monotonic += delta.total_seconds()

    def sleep(self, seconds: float) -> None:
        """A drop-in for ``time.sleep`` that advances this clock instead of waiting."""
        self.advance(seconds)


def utc_now() -> datetime:
    return datetime.now(UTC)
