"""Milestone 4: client-side rate limiting and a circuit breaker (module 07).

Both take a ``Clock`` and an async ``sleep``, so tests can run them in virtual time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from enum import StrEnum

from lpe.common.time import Clock

from .errors import CircuitOpen

Sleep = Callable[[float], Awaitable[None]]


class TokenBucket:
    """``rate`` requests per second on average, bursts of up to ``burst``."""

    def __init__(self, rate: float, burst: int, clock: Clock, sleep: Sleep) -> None:
        if rate <= 0 or burst < 1:
            raise ValueError("rate must be > 0 and burst >= 1")
        self.rate, self.burst = rate, burst
        self._clock, self._sleep = clock, sleep
        self._tokens = float(burst)
        self._updated = clock.monotonic()
        self._lock = asyncio.Lock()
        self.waits = 0

    def _refill(self) -> None:
        now = self._clock.monotonic()
        self._tokens = min(self.burst, self._tokens + (now - self._updated) * self.rate)
        self._updated = now

    async def acquire(self) -> None:
        async with self._lock:  # one waiter at a time: tokens are never double-spent
            self._refill()
            if self._tokens < 1:
                self.waits += 1
                await self._sleep((1 - self._tokens) / self.rate)
                self._refill()
            self._tokens -= 1


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Opens after ``threshold`` consecutive failed attempts; after ``reset_after`` seconds
    one trial is allowed (half-open): success closes it, failure opens it again."""

    def __init__(self, threshold: int, reset_after: float, clock: Clock) -> None:
        self.threshold, self.reset_after, self._clock = threshold, reset_after, clock
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self.rejections = 0

    @property
    def state(self) -> BreakerState:
        if (
            self._state is BreakerState.OPEN
            and self._clock.monotonic() - self._opened_at >= self.reset_after
        ):
            self._state = BreakerState.HALF_OPEN
        return self._state

    def check(self) -> None:
        if self.state is BreakerState.OPEN:
            self.rejections += 1
            raise CircuitOpen(self.reset_after - (self._clock.monotonic() - self._opened_at))

    def record_success(self) -> None:
        self._failures = 0
        self._state = BreakerState.CLOSED

    def record_failure(self) -> None:
        self._failures += 1
        if self._state is BreakerState.HALF_OPEN or self._failures >= self.threshold:
            self._state = BreakerState.OPEN
            self._opened_at = self._clock.monotonic()
