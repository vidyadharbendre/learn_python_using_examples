"""
Lesson 5 — Async API Clients: AsyncClient, Rate Limiting, and Async Retries
===========================================================================

Module 07_api_clients_resilience · Lesson 5 of 6 · Previous: circuit_breaker_and_fallbacks.py · Next: resilience_in_practice.py

Module 06 taught concurrency with a simulated transport. Here it meets real HTTP
tooling. ``httpx.AsyncClient`` has the same API as ``httpx.Client``, with ``await`` in
front, so everything from lessons 1–4 carries over. What's new is that you can now send
many requests at once, which means you must also **respect the API's limits**.

Two different limits matter:

- **Concurrency** (how many requests are in flight at once): a ``Semaphore`` (06), plus
  ``httpx.Limits`` for the connection pool.
- **Rate** (how many requests per second): a **token bucket**. Most APIs publish a rate
  limit ("10 requests/second, bursts of 20") and answer ``429`` when you exceed it.

What you will learn
-------------------
- ``httpx.AsyncClient`` with ``async with``, ``httpx.Limits``, and an async mock transport.
- A **token bucket** rate limiter: tokens refill at ``rate`` per second up to ``capacity``;
  each request spends one, and waits when the bucket is empty.
- Injecting ``clock`` and ``sleep`` together so tests run in *virtual* time: the fake
  sleep advances the fake clock, so "10 seconds" of rate limiting takes microseconds.
- **tenacity's ``AsyncRetrying``** as an ``async for`` loop, for retry policies built at
  runtime (per-client settings) instead of fixed decorators.
- Fetching many resources with a ``TaskGroup``, while every request goes through the
  rate limiter, the semaphore, and the retry policy.

Key concepts
------------
AsyncClient · connection limits · rate limit vs concurrency limit · token bucket · burst ·
virtual time · AsyncRetrying · TaskGroup

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 06_asyncio_concurrency (TaskGroup, Semaphore, Lock).
- httpx and tenacity (project dependencies). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/async_api_client.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k async_api_client

Try it yourself
---------------
1. Change the bucket to ``rate=5, capacity=1`` and then ``rate=5, capacity=10``. How does
   the time to send the first 10 requests change? What is the burst for?
2. Many APIs return ``X-RateLimit-Remaining``. Slow the bucket down when it gets low.
3. Remove the ``Lock`` from ``TokenBucket.acquire`` and run the tests. Which one fails,
   and why? (Think about what happens across the ``await self._sleep(...)``.)

Further reading
---------------
- httpx async support:   https://www.python-httpx.org/async/
- httpx pool limits:     https://www.python-httpx.org/advanced/resource-limits/
- Token bucket:          https://en.wikipedia.org/wiki/Token_bucket
- tenacity AsyncRetrying: https://tenacity.readthedocs.io/en/latest/#async-and-retry
- GitHub's REST API rate limits (a real-world example):
  https://docs.github.com/rest/using-the-rest-api/rate-limits-for-the-rest-api
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

# ======================================================================================
# TOKEN BUCKET RATE LIMITER
# ======================================================================================


class TokenBucket:
    """``rate`` tokens per second, holding at most ``capacity`` (the allowed burst)."""

    def __init__(
        self,
        rate: float,
        capacity: int,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if rate <= 0 or capacity < 1:
            raise ValueError("rate must be > 0 and capacity >= 1")
        self.rate = rate
        self.capacity = capacity
        self._clock = clock
        self._sleep = sleep
        self._tokens = float(capacity)  # start full: an initial burst is allowed
        self._updated = clock()
        self._lock = asyncio.Lock()  # one waiter at a time, so tokens aren't double-spent

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self.capacity, self._tokens + (now - self._updated) * self.rate)
        self._updated = now

    async def acquire(self) -> None:
        async with self._lock:
            self._refill()
            if self._tokens < 1:
                await self._sleep((1 - self._tokens) / self.rate)  # wait for the next token
                self._refill()
            self._tokens -= 1


# ======================================================================================
# THE ASYNC CLIENT
# ======================================================================================


class RetryableStatus(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _is_transient(exc: BaseException) -> bool:
    return isinstance(exc, RetryableStatus | httpx.TimeoutException | httpx.ConnectError)


@dataclass(frozen=True)
class ClientPolicy:
    rate_per_second: float = 10.0
    burst: int = 5
    max_in_flight: int = 4
    max_attempts: int = 3
    timeout: float = 5.0


class AsyncCatalogClient:
    def __init__(
        self,
        base_url: str,
        policy: ClientPolicy | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.policy = policy or ClientPolicy()
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=self.policy.timeout,
            limits=httpx.Limits(max_connections=self.policy.max_in_flight),
            transport=transport,
        )
        self._bucket = TokenBucket(self.policy.rate_per_second, self.policy.burst, clock, sleep)
        self._semaphore = asyncio.Semaphore(self.policy.max_in_flight)
        self._sleep = sleep
        self.requests_sent = 0

    async def __aenter__(self) -> AsyncCatalogClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._http.aclose()

    async def _get_once(self, path: str) -> dict[str, Any]:
        await self._bucket.acquire()  # rate limit: wait for a token
        async with self._semaphore:  # concurrency limit: wait for a slot
            self.requests_sent += 1
            response = await self._http.get(path)
        if response.status_code in (429, 502, 503, 504):
            raise RetryableStatus(response.status_code)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data

    async def get_json(self, path: str) -> dict[str, Any]:
        # Built per call from the policy, so each client can have its own settings.
        retrying = AsyncRetrying(
            retry=retry_if_exception(_is_transient),
            stop=stop_after_attempt(self.policy.max_attempts),
            wait=wait_exponential(multiplier=0.05, max=1.0),
            sleep=self._sleep,
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:  # an exception inside is recorded; tenacity decides what's next
                return await self._get_once(path)
        raise AssertionError("unreachable: reraise=True raises on the last attempt")

    async def get_many(self, paths: list[str]) -> dict[str, dict[str, Any] | str]:
        """Fetch all paths concurrently. Failures become error strings, not crashes."""

        async def one(path: str) -> dict[str, Any] | str:
            try:
                return await self.get_json(path)
            except httpx.HTTPStatusError as err:  # permanent (4xx): not retried
                return f"error: HTTP {err.response.status_code}"
            except (RetryableStatus, httpx.HTTPError) as err:  # still failing after retries
                return f"error: {err}"

        async with asyncio.TaskGroup() as tg:
            tasks = {path: tg.create_task(one(path)) for path in paths}
        return {path: task.result() for path, task in tasks.items()}


# ======================================================================================
# Demo helpers: virtual time and an async fake API
# ======================================================================================


@dataclass
class VirtualTime:
    """A clock plus a sleep that *advances* it. Rate-limit waits cost no real time."""

    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)  # still let other tasks run, like a real sleep would


@dataclass
class CatalogApi:
    """An async request handler: ``MockTransport`` accepts ``async def`` handlers too."""

    flaky_paths: dict[str, int] = field(default_factory=dict)  # path -> failures before success
    calls: dict[str, int] = field(default_factory=dict)

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls[path] = self.calls.get(path, 0) + 1
        await asyncio.sleep(0)
        if self.calls[path] <= self.flaky_paths.get(path, 0):
            return httpx.Response(503)
        if path.endswith("/missing"):
            return httpx.Response(404)
        return httpx.Response(200, json={"path": path, "name": path.rsplit("/", 1)[1].title()})


async def main() -> None:
    vt = VirtualTime()
    api = CatalogApi(flaky_paths={"/items/3": 2})
    policy = ClientPolicy(rate_per_second=5, burst=3, max_in_flight=2)
    paths = [f"/items/{i}" for i in range(1, 9)] + ["/items/missing"]

    async with AsyncCatalogClient(
        "https://catalog.example.test",
        policy,
        transport=httpx.MockTransport(api),
        clock=vt.clock,
        sleep=vt.sleep,
    ) as client:
        results = await client.get_many(paths)

    for path, result in results.items():
        print(f"{path:16} -> {result}")
    print(
        f"\n{client.requests_sent} requests ({len(paths)} paths + retries) for /items/3: {api.calls['/items/3']} calls"
    )
    print(
        f"virtual time: {vt.now:.2f}s -- at 5 req/s with a burst of 3, {client.requests_sent} requests need about {(client.requests_sent - 3) / 5:.1f}s"
    )


if __name__ == "__main__":
    asyncio.run(main())
