"""Retries with exponential back-off and jitter, for sync and async code.

The policy answers the four retry questions (module 07): what to retry
(``retry_on`` + ``retry_if``, and never a non-retryable ``AppError``), how many times
(``attempts``), how long to wait (``base_delay * multiplier**n``, capped, with jitter),
and what happens at the end (the last exception is re-raised).

``sleep`` and ``rng`` are injectable, so tests run instantly and deterministically.
"""

from __future__ import annotations

import asyncio
import functools
import random
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import ParamSpec, TypeVar

from .errors import AppError

P = ParamSpec("P")
R = TypeVar("R")
OnRetry = Callable[[int, BaseException, float], None]  # (attempt number, error, delay)


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.1
    multiplier: float = 2.0
    max_delay: float = 5.0
    jitter: float = 0.1  # +/- this fraction of each delay
    retry_on: tuple[type[BaseException], ...] = (Exception,)
    retry_if: Callable[[BaseException], bool] | None = None

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts must be at least 1")
        if self.base_delay < 0 or self.max_delay < 0 or not 0 <= self.jitter < 1:
            raise ValueError("delays must be >= 0 and jitter in [0, 1)")

    def should_retry(self, error: BaseException) -> bool:
        if isinstance(error, AppError) and not error.retryable:
            return False  # e.g. ValidationFailed: the next attempt gets the same answer
        if not isinstance(error, self.retry_on):
            return False
        return self.retry_if is None or self.retry_if(error)

    def delays(self, rng: random.Random | None = None) -> Iterator[float]:
        """The waits between attempts: ``attempts - 1`` of them."""
        rng = rng or random.Random()
        for n in range(self.attempts - 1):
            delay = min(self.base_delay * self.multiplier**n, self.max_delay)
            yield max(0.0, delay * (1 + rng.uniform(-self.jitter, self.jitter)))


def retry_call(
    func: Callable[[], R],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
    on_retry: OnRetry | None = None,
) -> R:
    delays = policy.delays(rng)
    attempt = 1
    while True:
        try:
            return func()
        except Exception as error:  # never catch KeyboardInterrupt / SystemExit
            delay = next(delays, None)
            if delay is None or not policy.should_retry(error):
                raise
            if on_retry:
                on_retry(attempt, error, delay)
            sleep(delay)
            attempt += 1


async def aretry_call(
    func: Callable[[], Awaitable[R]],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
    on_retry: OnRetry | None = None,
) -> R:
    delays = policy.delays(rng)
    attempt = 1
    while True:
        try:
            return await func()
        except Exception as error:  # never retry CancelledError (a BaseException)
            delay = next(delays, None)
            if delay is None or not policy.should_retry(error):
                raise
            if on_retry:
                on_retry(attempt, error, delay)
            await sleep(delay)
            attempt += 1


def retrying(
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: OnRetry | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorator form of ``retry_call``."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return retry_call(lambda: func(*args, **kwargs), policy, sleep=sleep, on_retry=on_retry)

        return wrapper

    return decorator
