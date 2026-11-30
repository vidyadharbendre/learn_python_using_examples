"""
Lesson 6 — Resilience in Practice: An Exchange-Rate Client That Keeps Working
=============================================================================

Module 07_api_clients_resilience · Lesson 6 of 6 · Previous: async_api_client.py · Next module: 08_fastapi_service

A checkout page shows prices in the customer's currency, using an external exchange-rate
API. That API is sometimes slow, sometimes returns 503, occasionally sends malformed
data, and once a year is down for an hour. The page must still load quickly and show a
sensible price. This lesson combines everything in the module into one client:

=====================================  ================================================
Requirement                            Tool (lesson)
=====================================  ================================================
Typed, validated data                  pydantic response model (2)
Transient errors retried, others not   tenacity ``AsyncRetrying`` + classification (3, 5)
No request takes too long overall      ``asyncio.timeout`` around all attempts (4)
Stop calling a dead service            circuit breaker (4)
Don't ask again for data we just got   fresh cache with a TTL
Still answer when the API is down      stale cache fallback, clearly labelled (4)
100 concurrent requests, one API call  **single-flight**: share one in-flight fetch
Know how it's doing                    counters for live / cached / stale / failed
=====================================  ================================================

What you will learn
-------------------
- The order resilience layers go in, from the outside in:
  ``cache -> single-flight -> circuit breaker -> deadline -> retries -> HTTP call``.
- **Single-flight** (request coalescing): when many tasks ask for the same thing at once,
  one fetches and the rest await the same ``asyncio.Task``.
- ``Decimal`` for money and rates, and labelling every answer with its ``source`` and age.
- Testing the whole stack with a scripted async fake API and virtual time.

Key concepts
------------
defence in depth · layering order · TTL cache · stale-if-error · single-flight /
request coalescing · total deadline · observability counters

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5. 04_pydantic_models. 06_asyncio_concurrency.
- httpx, tenacity, and pydantic (project dependencies). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/resilience_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k resilience_in_practice

Try it yourself
---------------
1. Add ``max_stale``: refuse rates older than 24 hours and raise ``RatesUnavailable``.
2. Some APIs return HTTP 200 with ``{"error": "quota exceeded"}``. Make that a clear,
   non-retried error instead of a pydantic validation failure.
3. Move ``CircuitBreaker`` and the cache into their own module and reuse them from a
   second client. (Module 12_clean_architecture discusses where such code should live.)

Further reading
---------------
- Release It! (Michael Nygard), "Stability Patterns"
- "stale-if-error" in HTTP caching (RFC 5861): https://www.rfc-editor.org/rfc/rfc5861
- Go's singleflight package (the idea, in another language):
  https://pkg.go.dev/golang.org/x/sync/singleflight
- AWS Builders' Library, "Caching challenges and strategies":
  https://aws.amazon.com/builders-library/caching-challenges-and-strategies/
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

# ======================================================================================
# Data and errors
# ======================================================================================


class RatesResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    base: str
    date: date
    rates: dict[str, Decimal]


class RatesUnavailable(Exception):
    """No live rates and no cached rates: the caller must decide what to show."""


class TransientApiError(Exception):
    pass


class PermanentApiError(Exception):
    pass


Source = Literal["live", "cache", "stale"]


@dataclass(frozen=True)
class Conversion:
    amount: Decimal
    currency: str
    converted: Decimal
    target: str
    rate: Decimal
    source: Source
    age_seconds: float


# ======================================================================================
# A condensed circuit breaker (lesson 4 explains every line)
# ======================================================================================


class CircuitOpen(Exception):
    pass


@dataclass
class CircuitBreaker:
    failure_threshold: int = 3
    reset_timeout: float = 30.0
    clock: Clock = time.monotonic
    failures: int = 0
    opened_at: float | None = None

    def check(self) -> None:
        if self.opened_at is not None and self.clock() - self.opened_at < self.reset_timeout:
            raise CircuitOpen("exchange-rate API circuit is open")
        # either closed, or cool-down over (half-open): let the call through

    def record(self, ok: bool) -> None:
        if ok:
            self.failures, self.opened_at = 0, None
            return
        self.failures += 1
        if self.failures >= self.failure_threshold or self.opened_at is not None:
            self.opened_at = self.clock()  # open (or re-open after a failed trial)


# ======================================================================================
# The client
# ======================================================================================


@dataclass(frozen=True)
class RatesPolicy:
    fresh_for: float = 60.0  # serve from cache without calling the API
    total_deadline: float = 2.0  # all attempts together
    request_timeout: float = 0.5  # one attempt
    max_attempts: int = 3


@dataclass
class _CacheEntry:
    rates: RatesResponse
    fetched_at: float


class ExchangeRateClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        policy: RatesPolicy | None = None,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._http = http
        self.policy = policy or RatesPolicy()
        self._clock = clock
        self._sleep = sleep
        self._breaker = CircuitBreaker(clock=clock)
        self._cache: dict[str, _CacheEntry] = {}
        self._in_flight: dict[str, asyncio.Task[RatesResponse]] = {}
        self.stats: Counter[str] = Counter()  # live / cache / stale / unavailable / api_calls

    # --- innermost layers: one HTTP call, then retries, then the deadline ------------

    async def _call_api(self, base: str) -> RatesResponse:
        self.stats["api_calls"] += 1
        try:
            response = await self._http.get(
                "/latest", params={"base": base}, timeout=self.policy.request_timeout
            )
        except httpx.TimeoutException as err:
            raise TransientApiError("timeout") from err
        except httpx.TransportError as err:
            raise TransientApiError(type(err).__name__) from err
        if response.status_code in (429, 502, 503, 504):
            raise TransientApiError(f"HTTP {response.status_code}")
        if response.is_error:
            raise PermanentApiError(f"HTTP {response.status_code}")
        try:
            return RatesResponse.model_validate_json(response.content)
        except ValidationError as err:
            raise PermanentApiError(f"malformed response ({err.error_count()} errors)") from err

    async def _fetch_with_retries(self, base: str) -> RatesResponse:
        async with asyncio.timeout(self.policy.total_deadline):  # the whole budget
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(lambda e: isinstance(e, TransientApiError)),
                stop=stop_after_attempt(self.policy.max_attempts),
                wait=wait_exponential(multiplier=0.1, max=1.0),
                sleep=self._sleep,
                reraise=True,
            ):
                with attempt:
                    return await self._call_api(base)
        raise AssertionError("unreachable")

    # --- middle layers: circuit breaker, then single-flight --------------------------

    async def _guarded_fetch(self, base: str) -> RatesResponse:
        self._breaker.check()  # raises CircuitOpen without touching the API
        try:
            rates = await self._fetch_with_retries(base)
        except (TransientApiError, PermanentApiError, TimeoutError):
            self._breaker.record(ok=False)
            raise
        self._breaker.record(ok=True)
        self._cache[base] = _CacheEntry(rates, self._clock())
        return rates

    async def _single_flight(self, base: str) -> RatesResponse:
        task = self._in_flight.get(base)
        if task is None:  # nobody is fetching this yet: we start the one fetch
            task = asyncio.create_task(self._guarded_fetch(base))
            self._in_flight[base] = task
            task.add_done_callback(lambda done: self._forget(base, done))
        # shield: if THIS caller is cancelled, the shared fetch keeps going for the others
        return await asyncio.shield(task)

    def _forget(self, base: str, done: asyncio.Task[RatesResponse]) -> None:
        # Remove only the task that just finished: a newer fetch may already be running.
        if self._in_flight.get(base) is done:
            del self._in_flight[base]
        if not done.cancelled():
            done.exception()  # mark any error as retrieved (avoids "never retrieved" warnings)

    # --- outermost layer: cache, and the public API -----------------------------------

    async def rates(self, base: str) -> tuple[RatesResponse, Source, float]:
        entry = self._cache.get(base)
        if entry and self._clock() - entry.fetched_at < self.policy.fresh_for:
            self.stats["cache"] += 1
            return entry.rates, "cache", self._clock() - entry.fetched_at
        try:
            fresh = await self._single_flight(base)
            self.stats["live"] += 1
            return fresh, "live", 0.0
        except (TransientApiError, PermanentApiError, TimeoutError, CircuitOpen) as err:
            if entry is not None:  # stale-if-error: old data, clearly labelled
                self.stats["stale"] += 1
                return entry.rates, "stale", self._clock() - entry.fetched_at
            self.stats["unavailable"] += 1
            raise RatesUnavailable(f"no rates for {base}: {type(err).__name__}: {err}") from err

    async def convert(self, amount: Decimal, currency: str, target: str) -> Conversion:
        rates, source, age = await self.rates(currency)
        if target not in rates.rates:
            raise RatesUnavailable(f"no {currency}->{target} rate")
        rate = rates.rates[target]
        converted = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        return Conversion(amount, currency, converted, target, rate, source, age)


# ======================================================================================
# Demo helpers: virtual time and a scripted async API
# ======================================================================================


@dataclass
class VirtualTime:
    now: float = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


@dataclass
class RatesApi:
    """``mode`` controls the next responses: "ok", "503", "garbage", or "hang"."""

    mode: str = "ok"
    calls: int = 0
    rates: dict[str, str] = field(
        default_factory=lambda: {"EUR": "0.92", "GBP": "0.79", "INR": "83.12"}
    )

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        await asyncio.sleep(0.001)  # a little real latency, so concurrent callers overlap
        if self.mode == "503":
            return httpx.Response(503)
        if self.mode == "garbage":
            return httpx.Response(200, json={"base": "USD", "rates": "n/a"})
        if self.mode == "hang":
            await asyncio.sleep(3600)  # only a timeout gets us out of this
        return httpx.Response(
            200,
            json={"base": request.url.params["base"], "date": "2026-11-30", "rates": self.rates},
        )


async def main() -> None:
    vt, api = VirtualTime(), RatesApi()
    async with httpx.AsyncClient(
        base_url="https://rates.example.test", transport=httpx.MockTransport(api)
    ) as http:
        client = ExchangeRateClient(
            http,
            RatesPolicy(fresh_for=60, request_timeout=0.05, total_deadline=0.5),
            clock=vt.clock,
            sleep=vt.sleep,
        )

        async def show(label: str) -> None:
            try:
                c = await client.convert(Decimal("49.99"), "USD", "EUR")
                print(
                    f"t={vt.now:>5.1f}s {label:34} -> {c.converted} EUR [{c.source}, age {c.age_seconds:.0f}s]"
                )
            except RatesUnavailable as err:
                print(f"t={vt.now:>5.1f}s {label:34} -> unavailable: {err}")

        results = await asyncio.gather(
            *(client.convert(Decimal("10"), "USD", "GBP") for _ in range(100))
        )
        print(
            f"100 concurrent conversions -> {results[0].converted} GBP, API calls: {api.calls} (single-flight)"
        )

        await show("within TTL")
        vt.now += 61
        api.mode = "503"
        await show("TTL expired, API returns 503")
        api.mode = "garbage"
        vt.now += 61
        await show("API sends malformed data")
        await show("again: circuit opens after 3 fails")
        calls_before = api.calls
        await show("circuit open: no API call")
        print(f"{'':42}(API calls during that request: {api.calls - calls_before})")
        api.mode = "ok"
        vt.now += 31
        await show("cool-down over, API recovered")

    print("\nstats:", dict(client.stats))


if __name__ == "__main__":
    asyncio.run(main())
