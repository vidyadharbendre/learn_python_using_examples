"""
Lesson 6 — Concurrency in Practice: A Robust Concurrent Fetcher
===============================================================

Module 06_asyncio_concurrency · Lesson 6 of 6 · Previous: threads_and_processes.py · Next module: 07_api_clients_resilience

The task: fetch 20 product pages from a flaky, slow API as fast as possible, **without**
overloading it, hanging forever, or losing track of what failed. Each tool from this
module solves one part of the problem:

========================================  ==============================================
Requirement                               Tool
========================================  ==============================================
Many requests at once                     ``TaskGroup`` (lesson 2)
At most N in flight (be polite)           ``Semaphore`` (lesson 3)
No request may hang                       ``asyncio.timeout`` per attempt (lesson 2)
Transient errors are retried              retry with back-off (lesson 4)
Permanent errors are NOT retried          separate exception types
One failure doesn't sink the batch        each fetch returns a ``FetchResult``
Code is testable without a network        the transport is injected (02_solid, DIP)
========================================  ==============================================

What you will learn
-------------------
- Designing a ``Transport`` Protocol and a ``FakeTransport`` that simulates latency,
  timeouts, transient errors, and "404 not found", fully deterministic for tests.
- Telling **transient** errors (retry: timeouts, 503) from **permanent** ones (don't
  retry: 404), and why retrying everything makes outages worse.
- Combining semaphore + timeout + retry in the right order (the timeout applies to each
  attempt; the semaphore is released while backing off).
- Producing a summary report: successes, failures with reasons, attempts, and timing.

Key concepts
------------
bounded concurrency · per-attempt timeout · transient vs permanent errors ·
retry with back-off · partial failure · dependency injection · deterministic fakes

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5. 05_design_patterns (Adapter, Strategy).
- Nothing to install: the "API" is simulated, so no network is needed.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/concurrency_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k concurrency_in_practice

Try it yourself
---------------
1. Add a ``deadline`` for the whole batch (``asyncio.timeout`` around the TaskGroup).
   What should the report say about products that were still in flight?
2. Add "jitter" to the back-off (a random 0–50% extra) and explain why it helps when
   many clients retry at the same moment.
3. Write an ``HttpxTransport`` that implements ``Transport`` with ``httpx.AsyncClient``
   (a project dependency). Module 07 does this properly; nothing else here changes.

Further reading
---------------
- AWS Architecture Blog, "Exponential Backoff And Jitter":
  https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/
- Google SRE book, "Handling Overload":
  https://sre.google/sre-book/handling-overload/
- httpx async client: https://www.python-httpx.org/async/
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

# ======================================================================================
# The transport boundary: what our code needs from "the network"
# ======================================================================================


class TransientError(Exception):
    """Worth retrying: the next attempt may succeed (timeouts, 503, connection reset)."""


class PermanentError(Exception):
    """Not worth retrying: the answer won't change (404, 400, invalid credentials)."""


class Transport(Protocol):
    async def get(self, path: str) -> str: ...


@dataclass
class FakeTransport:
    """A scripted API. ``script[path]`` lists what each successive call does:

    a float (seconds) = succeed after that delay; "503" = transient error; "404" =
    permanent error; "hang" = never answer (only a timeout saves you).
    Paths without a script succeed after ``default_latency``.
    """

    script: dict[str, list[float | str]] = field(default_factory=dict)
    default_latency: float = 0.01
    calls: dict[str, int] = field(default_factory=dict)
    in_flight: int = 0
    peak_in_flight: int = 0

    async def get(self, path: str) -> str:
        attempt = self.calls.get(path, 0)
        self.calls[path] = attempt + 1
        steps = self.script.get(path, [])
        step = steps[min(attempt, len(steps) - 1)] if steps else self.default_latency
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            if step == "hang":
                await asyncio.Event().wait()  # waits forever, until cancelled
            if step == "503":
                await asyncio.sleep(self.default_latency)
                raise TransientError(f"{path}: 503 service unavailable")
            if step == "404":
                raise PermanentError(f"{path}: 404 not found")
            await asyncio.sleep(float(step))
            return f"<product page {path}>"
        finally:
            self.in_flight -= 1


# ======================================================================================
# The fetcher
# ======================================================================================


@dataclass(frozen=True)
class FetchPolicy:
    max_in_flight: int = 5
    attempt_timeout: float = 0.2
    max_attempts: int = 3
    base_backoff: float = 0.01


@dataclass(frozen=True)
class FetchResult:
    path: str
    ok: bool
    attempts: int
    body: str = ""
    error: str = ""


@dataclass(frozen=True)
class BatchReport:
    results: list[FetchResult]
    seconds: float

    @property
    def succeeded(self) -> list[FetchResult]:
        return [r for r in self.results if r.ok]

    @property
    def failed(self) -> list[FetchResult]:
        return [r for r in self.results if not r.ok]

    def summary(self) -> str:
        retried = sum(1 for r in self.results if r.attempts > 1)
        return (
            f"{len(self.succeeded)}/{len(self.results)} ok, {len(self.failed)} failed, "
            f"{retried} needed retries, {self.seconds:.2f}s"
        )


class ConcurrentFetcher:
    def __init__(
        self,
        transport: Transport,
        policy: FetchPolicy | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._transport = transport
        self._policy = policy or FetchPolicy()
        self._sleep = sleep
        self._semaphore = asyncio.Semaphore(self._policy.max_in_flight)

    async def fetch_one(self, path: str) -> FetchResult:
        """Never raises: every outcome becomes a FetchResult."""
        policy = self._policy
        last_error = ""
        for attempt in range(1, policy.max_attempts + 1):
            try:
                async with self._semaphore:  # hold a slot only while actually requesting
                    async with asyncio.timeout(policy.attempt_timeout):  # per attempt
                        body = await self._transport.get(path)
                return FetchResult(path, ok=True, attempts=attempt, body=body)
            except PermanentError as err:
                return FetchResult(path, ok=False, attempts=attempt, error=str(err))
            except TimeoutError:
                last_error = f"timed out after {policy.attempt_timeout}s"
            except TransientError as err:
                last_error = str(err)
            if attempt < policy.max_attempts:
                await self._sleep(policy.base_backoff * 2 ** (attempt - 1))  # slot is free now
        return FetchResult(path, ok=False, attempts=policy.max_attempts, error=last_error)

    async def fetch_all(self, paths: list[str]) -> BatchReport:
        loop = asyncio.get_running_loop()
        start = loop.time()
        async with asyncio.TaskGroup() as tg:  # fetch_one never raises, so no task is cancelled
            tasks = [tg.create_task(self.fetch_one(path)) for path in paths]
        return BatchReport([task.result() for task in tasks], loop.time() - start)


def demo_transport() -> FakeTransport:
    return FakeTransport(
        script={
            "/products/3": ["503", "503", 0.01],  # recovers on the 3rd attempt
            "/products/7": ["404"],  # permanent: tried once
            "/products/11": ["hang", 0.01],  # first attempt hangs; the timeout saves us
            "/products/15": ["503"],  # down for good: gives up after 3 attempts
        },
        default_latency=0.03,
    )


async def main() -> None:
    transport = demo_transport()
    fetcher = ConcurrentFetcher(transport, FetchPolicy(max_in_flight=5, attempt_timeout=0.1))
    paths = [f"/products/{i}" for i in range(20)]
    report = await fetcher.fetch_all(paths)

    print(report.summary())
    print(f"peak requests in flight: {transport.peak_in_flight} (limit 5)")
    for result in report.results:
        if not result.ok or result.attempts > 1:
            status = "ok  " if result.ok else "FAIL"
            print(f"  {status} {result.path:14} attempts={result.attempts} {result.error}")


if __name__ == "__main__":
    asyncio.run(main())
