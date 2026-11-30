"""
Lesson 4 — Circuit Breakers, Fallbacks, and Time Budgets
========================================================

Module 07_api_clients_resilience · Lesson 4 of 6 · Previous: retries_with_tenacity.py · Next: async_api_client.py

Retries handle *short* blips. When a dependency is down for minutes, retrying every
request makes things worse: each caller waits through timeouts and back-offs, threads
and connections pile up, and the struggling service gets hammered just as it tries to
recover. Three tools help:

- A **circuit breaker** notices "this keeps failing" and **fails fast** for a while,
  without even calling the service. After a cool-down it lets one trial request through
  to check whether the service has recovered.
- A **fallback** gives a degraded but useful answer when the real one isn't available:
  the last known value (marked stale), a default, or "try again later".
- A **time budget** (deadline) caps the *total* time an operation may take, across all
  attempts, so retries can't make one request take a minute.

What you will learn
-------------------
- The breaker's three states, as a small state machine (05_design_patterns lesson 6)::

      CLOSED --(N failures in a row)--> OPEN --(reset_timeout passes)--> HALF_OPEN
        ^                                ^                                  |
        +-------(trial succeeds)---------+---------(trial fails)-----------+

- Injecting a **clock** (``Callable[[], float]``) so tests move time forward instantly.
- Counting only the failures that mean "the service is unhealthy" (not 404s).
- ``StaleCache``: serve the last good value, with its age, when the live call fails.
- ``Deadline``: remaining time shrinks with each attempt; stop before it runs out.
- Returning *where* an answer came from (``live``/``stale``/``default``), so callers and
  dashboards can tell a healthy answer from a degraded one.

Key concepts
------------
circuit breaker · fail fast · half-open · graceful degradation · fallback · stale data ·
time budget / deadline · injected clock

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 05_design_patterns/patterns_in_practice.py (state
  machines) and decorators_and_proxies.py (wrapping calls).
- httpx (a project dependency). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/circuit_breaker_and_fallbacks.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k circuit_breaker

Try it yourself
---------------
1. Make the breaker open on a failure *rate* instead of a streak: more than 50% of the
   last 10 calls failed.
2. In half-open state, allow 3 trial calls and close only if all 3 succeed.
3. Give ``PriceService`` a ``max_stale`` setting: refuse to serve cached prices older than
   10 minutes, and return the default instead. Why might a *wrong* price be worse than none?

Further reading
---------------
- Martin Fowler, "CircuitBreaker": https://martinfowler.com/bliki/CircuitBreaker.html
- Michael Nygard, *Release It!* (2nd ed.), chapters on stability patterns
- Azure Architecture Center, circuit breaker pattern:
  https://learn.microsoft.com/azure/architecture/patterns/circuit-breaker
- AWS Builders' Library, "Avoiding fallback in distributed systems" (when fallbacks hurt):
  https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, ParamSpec, TypeVar

import httpx

P = ParamSpec("P")
R = TypeVar("R")
Clock = Callable[[], float]

# ======================================================================================
# CIRCUIT BREAKER
# ======================================================================================


class BreakerState(StrEnum):
    CLOSED = "closed"  # normal: calls go through, failures are counted
    OPEN = "open"  # failing fast: calls are refused without touching the service
    HALF_OPEN = "half_open"  # cool-down over: one trial call decides


class CircuitOpenError(Exception):
    def __init__(self, name: str, retry_in: float) -> None:
        super().__init__(f"circuit {name!r} is open; retry in {retry_in:.1f}s")
        self.retry_in = retry_in


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        reset_timeout: float = 30.0,
        counts_as_failure: Callable[[Exception], bool] = lambda exc: True,
        clock: Clock = time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._counts_as_failure = counts_as_failure
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self.transitions: list[str] = []  # for demos, tests, and metrics

    @property
    def state(self) -> BreakerState:
        if (
            self._state is BreakerState.OPEN
            and self._clock() - self._opened_at >= self.reset_timeout
        ):
            self._move_to(BreakerState.HALF_OPEN)  # time is up: allow a trial
        return self._state

    def call(self, func: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        if self.state is BreakerState.OPEN:
            retry_in = self.reset_timeout - (self._clock() - self._opened_at)
            raise CircuitOpenError(self.name, retry_in)
        try:
            result = func(*args, **kwargs)
        except Exception as exc:
            if self._counts_as_failure(exc):
                self._on_failure()
            raise
        self._on_success()
        return result

    def _on_success(self) -> None:
        self._failures = 0
        if self._state is not BreakerState.CLOSED:
            self._move_to(BreakerState.CLOSED)

    def _on_failure(self) -> None:
        self._failures += 1
        if self._state is BreakerState.HALF_OPEN or self._failures >= self.failure_threshold:
            self._opened_at = self._clock()
            self._move_to(BreakerState.OPEN)

    def _move_to(self, new: BreakerState) -> None:
        self.transitions.append(f"{self._state} -> {new}")
        self._state = new


# ======================================================================================
# FALLBACK: the last good value, with its age
# ======================================================================================


@dataclass
class StaleCache:
    clock: Clock = time.monotonic
    _entries: dict[str, tuple[float, float]] = field(
        default_factory=dict
    )  # key -> (value, stored_at)

    def put(self, key: str, value: float) -> None:
        self._entries[key] = (value, self.clock())

    def get(self, key: str) -> tuple[float, float] | None:
        """Returns (value, age_in_seconds), or None if we never saw this key."""
        if key not in self._entries:
            return None
        value, stored_at = self._entries[key]
        return value, self.clock() - stored_at


# ======================================================================================
# TIME BUDGET
# ======================================================================================


@dataclass
class Deadline:
    seconds: float
    clock: Clock = time.monotonic
    _start: float = field(init=False)

    def __post_init__(self) -> None:
        self._start = self.clock()

    def remaining(self) -> float:
        return max(0.0, self.seconds - (self.clock() - self._start))

    def expired(self) -> bool:
        return self.remaining() == 0.0

    def timeout_for_next_call(self, per_call: float) -> float:
        """Each attempt gets its usual timeout, but never more than what's left."""
        return min(per_call, self.remaining())


# ======================================================================================
# Putting them together: a price lookup that degrades gracefully
# ======================================================================================

Source = Literal["live", "stale", "default"]


@dataclass(frozen=True)
class PriceAnswer:
    sku: str
    price: float | None
    source: Source
    note: str = ""


def is_service_failure(exc: Exception) -> bool:
    """A 404 means the service is healthy and answered; don't count it against the breaker."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.RequestError)


class PriceService:
    def __init__(
        self,
        client: httpx.Client,
        breaker: CircuitBreaker,
        cache: StaleCache,
        default_price: float | None = None,
    ) -> None:
        self._client = client
        self._breaker = breaker
        self._cache = cache
        self._default = default_price

    def _fetch(self, sku: str) -> float:
        response = self._client.get(f"/prices/{sku}")
        response.raise_for_status()
        price: float = response.json()["price"]
        return price

    def price(self, sku: str) -> PriceAnswer:
        try:
            value = self._breaker.call(self._fetch, sku)
        except (CircuitOpenError, httpx.HTTPError) as err:
            reason = "circuit open" if isinstance(err, CircuitOpenError) else type(err).__name__
            cached = self._cache.get(sku)
            if cached is not None:
                value, age = cached
                return PriceAnswer(sku, value, "stale", f"{reason}; cached {age:.0f}s ago")
            return PriceAnswer(sku, self._default, "default", reason)
        self._cache.put(sku, value)
        return PriceAnswer(sku, value, "live")


# ======================================================================================
# Demo helpers: a fake clock and a pricing API we can switch off and on
# ======================================================================================


@dataclass
class FakeClock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class PricingApi:
    up: bool = True
    requests: int = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if not self.up:
            return httpx.Response(503, json={"detail": "down for maintenance"})
        return httpx.Response(200, json={"price": 19.99})


def main() -> None:
    clock, api = FakeClock(), PricingApi()
    breaker = CircuitBreaker(
        "pricing",
        failure_threshold=3,
        reset_timeout=30,
        counts_as_failure=is_service_failure,
        clock=clock,
    )
    with httpx.Client(
        base_url="https://pricing.example.test", transport=httpx.MockTransport(api)
    ) as client:
        service = PriceService(client, breaker, StaleCache(clock=clock), default_price=None)

        def ask(label: str) -> None:
            answer = service.price("MUG")
            print(
                f"t={clock.now:>4.0f}s {label:30} -> {answer.source:7} {answer.price} {answer.note:34} [{breaker.state}, api calls={api.requests}]"
            )

        ask("healthy")
        api.up = False
        clock.advance(60)
        for i in range(1, 4):
            ask(f"api down, call {i}")
        ask("breaker open: fail fast")
        clock.advance(31)
        ask("half-open trial (still down)")
        api.up = True
        clock.advance(31)
        ask("half-open trial (recovered)")
        ask("healthy again")
    print("breaker transitions:", breaker.transitions)

    clock = FakeClock()
    deadline = Deadline(2.0, clock=clock)
    for attempt in range(1, 5):
        timeout = deadline.timeout_for_next_call(per_call=0.8)
        print(
            f"attempt {attempt}: timeout {timeout:.1f}s (budget left {deadline.remaining():.1f}s)"
        )
        clock.advance(timeout)  # pretend the attempt used its full timeout
        if deadline.expired():
            print("deadline reached: stop retrying")
            break


if __name__ == "__main__":
    main()
