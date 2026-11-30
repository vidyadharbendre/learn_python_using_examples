"""
Lesson 1 — Async Basics: Coroutines, await, and Running Things Concurrently
===========================================================================

Module 06_asyncio_concurrency · Lesson 1 of 6 · Previous module: 05_design_patterns · Next: tasks_and_taskgroups.py

Most programs spend their time **waiting**: for a web API, a database, a file. While one
request waits, the CPU sits idle. ``asyncio`` lets one thread juggle many waits at once:
when a coroutine reaches ``await`` on something slow, it *pauses* and the **event loop**
runs another coroutine until the first one's result is ready.

This is **concurrency** (many tasks in progress, taking turns), not **parallelism** (many
things computing at the same instant, which lesson 5 covers with processes).

What you will learn
-------------------
- ``async def`` defines a **coroutine function**; calling it returns a coroutine object
  that does nothing until it is awaited or scheduled.
- ``await`` pauses the current coroutine until the awaited one finishes.
- ``asyncio.run(main())`` starts the event loop: the one entry point from sync code.
- Sequential awaits (one after another) vs ``asyncio.gather`` (all at once): 3 x 0.1 s
  of waiting takes 0.3 s sequentially but about 0.1 s concurrently.
- ``asyncio.create_task``: start something now, await its result later.
- The two classic mistakes: forgetting ``await``, and calling blocking code (``time.sleep``,
  ``requests.get``) inside a coroutine, which freezes *every* task.

Key concepts
------------
coroutine · event loop · await · concurrency vs parallelism · gather · task · blocking call

Prerequisites
-------------
- Python 3.11 or newer. 00_basics/functions.py. 05_design_patterns (for the later lessons).
- Nothing to install: ``asyncio`` is in the standard library.
- Tests use ``pytest-asyncio`` (installed by ``pip install -e ".[dev]"``) with
  ``asyncio_mode = "auto"`` in pyproject.toml, so ``async def test_...`` just works.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/async_basics.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k async_basics

Try it yourself
---------------
1. In ``main``, remove the ``await`` from ``await fetch_price("AAPL")``. What gets printed,
   and what warning appears when the program exits?
2. Change ``fetch_all_concurrently`` to fetch 100 symbols. Does it take 100x longer?
3. Replace ``asyncio.sleep`` with ``time.sleep`` in ``fetch_price``. What happens to the
   concurrent timing, and why? (Then run with ``PYTHONASYNCIODEBUG=1``.)

Further reading
---------------
- asyncio overview:       https://docs.python.org/3/library/asyncio.html
- Coroutines and tasks:   https://docs.python.org/3/library/asyncio-task.html
- Developing with asyncio (debug mode, blocking calls):
  https://docs.python.org/3/library/asyncio-dev.html
- Real Python, "Async IO in Python: A Complete Walkthrough":
  https://realpython.com/async-io-python/
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

# Pretend these come from a slow remote API.
PRICES = {"AAPL": Decimal("190.10"), "MSFT": Decimal("410.55"), "GOOG": Decimal("141.80")}
LATENCY = 0.1  # seconds per "request"


async def fetch_price(symbol: str, latency: float = LATENCY) -> Decimal:
    """A coroutine. ``await asyncio.sleep`` stands in for waiting on the network."""
    await asyncio.sleep(latency)  # pauses THIS coroutine; the loop runs others meanwhile
    if symbol not in PRICES:
        raise KeyError(f"unknown symbol {symbol!r}")
    return PRICES[symbol]


async def fetch_all_sequentially(symbols: list[str]) -> dict[str, Decimal]:
    """Each await finishes before the next starts: total time = sum of latencies."""
    return {symbol: await fetch_price(symbol) for symbol in symbols}


async def fetch_all_concurrently(symbols: list[str]) -> dict[str, Decimal]:
    """All requests wait at the same time: total time ~ the slowest one.

    ``gather`` returns results in the same order as its arguments, not finishing order.
    """
    prices = await asyncio.gather(*(fetch_price(symbol) for symbol in symbols))
    return dict(zip(symbols, prices, strict=True))


async def start_now_await_later() -> tuple[Decimal, str]:
    """``create_task`` schedules a coroutine immediately; you collect the result later."""
    task = asyncio.create_task(fetch_price("MSFT"))  # starts running at the next await
    other_work = await prepare_report()  # meanwhile, do something else
    return await task, other_work


async def prepare_report() -> str:
    await asyncio.sleep(LATENCY)
    return "report ready"


@dataclass(frozen=True)
class Timed:
    label: str
    seconds: float


async def timed(label: str, work: Callable[[], Awaitable[object]]) -> Timed:
    start = time.perf_counter()
    await work()
    return Timed(label, time.perf_counter() - start)


async def blocking_mistake(n: int = 3, delay: float = LATENCY) -> float:
    """time.sleep() blocks the whole thread, so 'concurrent' tasks run one at a time."""

    async def bad_task() -> None:
        time.sleep(delay)  # WRONG inside async code: the event loop can't switch tasks

    start = time.perf_counter()
    await asyncio.gather(*(bad_task() for _ in range(n)))
    return time.perf_counter() - start


async def main() -> None:
    symbols = list(PRICES)
    print("one price:", await fetch_price("AAPL"))

    sequential = await timed("sequential", lambda: fetch_all_sequentially(symbols))
    concurrent = await timed("concurrent (gather)", lambda: fetch_all_concurrently(symbols))
    for result in (sequential, concurrent):
        print(f"{result.label:22} {result.seconds:.2f}s for {len(symbols)} requests")

    print("create_task:", await start_now_await_later())

    try:
        await fetch_all_concurrently(["AAPL", "NOPE"])
    except KeyError as err:
        print("gather re-raises the first error:", err)

    print(
        f"blocking time.sleep in 3 'concurrent' tasks: {await blocking_mistake():.2f}s (no speed-up)"
    )

    coroutine = fetch_price("GOOG")  # calling it does NOT run it...
    print("calling without await gives:", type(coroutine).__name__)
    print("...awaiting it runs it:", await coroutine)


if __name__ == "__main__":
    asyncio.run(main())  # the single bridge from normal (sync) code into async code
