"""
Lesson 3 — Limits and Queues: Semaphores, Producer/Consumer, and Backpressure
============================================================================

Module 06_asyncio_concurrency · Lesson 3 of 6 · Previous: tasks_and_taskgroups.py · Next: async_patterns.py

``gather`` on 10,000 URLs starts 10,000 requests at once. The remote API rate-limits
you, your machine runs out of sockets, and everything fails together. Real systems need
**limits**: "at most 5 requests in flight", "at most 100 items waiting".

What you will learn
-------------------
- ``asyncio.Semaphore(n)``: at most ``n`` coroutines inside ``async with sem:`` at once.
- Measuring concurrency honestly: a ``ConcurrencyProbe`` records the peak number of
  tasks in flight, so tests check *behaviour*, not fragile timings.
- **Producer/consumer** with ``asyncio.Queue``: producers ``put`` work, a fixed pool of
  workers ``get`` it. The worker count is the concurrency limit.
- **Backpressure**: ``Queue(maxsize=n)`` makes ``put`` wait when the queue is full, so a
  fast producer slows down to the consumers' speed instead of using unbounded memory.
- **Graceful shutdown**: ``queue.join()`` waits until every item is processed
  (``task_done``), then the workers are cancelled.
- ``asyncio.Lock``: protecting shared state that's changed across an ``await``.

Key concepts
------------
semaphore · bounded concurrency · queue · producer/consumer · worker pool · backpressure ·
task_done/join · graceful shutdown · lock

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/limits_and_queues.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k limits_and_queues

Try it yourself
---------------
1. Run ``fetch_with_limit`` with limits 1, 3, and 10 for 10 items. How do the peak and
   the total time change?
2. Make one item in ``process_with_workers`` raise. What happens if the worker doesn't
   call ``task_done()`` in a ``finally``? (Hint: ``join()`` waits forever.)
3. Remove the ``Lock`` from ``Counter.add_slowly`` and run ``count_concurrently``. Why is
   the total wrong even though asyncio uses only one thread?

Further reading
---------------
- Synchronization primitives: https://docs.python.org/3/library/asyncio-sync.html
- Queues (with a worker-pool example): https://docs.python.org/3/library/asyncio-queue.html
- Backpressure explained: https://lucumr.pocoo.org/2020/1/1/async-pressure/
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass
class ConcurrencyProbe:
    """Counts how many coroutines are inside ``track()`` right now, and the peak."""

    current: int = 0
    peak: int = 0

    async def track(self, seconds: float) -> None:
        self.current += 1
        self.peak = max(self.peak, self.current)
        try:
            await asyncio.sleep(seconds)
        finally:
            self.current -= 1


# ======================================================================================
# Semaphore: cap the number of coroutines doing something at once
# ======================================================================================


async def fetch_with_limit(
    items: list[int], limit: int, probe: ConcurrencyProbe, seconds: float = 0.02
) -> list[int]:
    semaphore = asyncio.Semaphore(limit)

    async def fetch(item: int) -> int:
        async with semaphore:  # waits here while `limit` others are inside
            await probe.track(seconds)
            return item * 10

    # All coroutines start, but only `limit` get past the semaphore at a time.
    return await asyncio.gather(*(fetch(item) for item in items))


# ======================================================================================
# Queue + worker pool: producer/consumer with backpressure
# ======================================================================================


@dataclass
class PipelineStats:
    processed: list[int] = field(default_factory=list)
    failed: list[tuple[int, str]] = field(default_factory=list)
    max_queue_size: int = 0


async def process_with_workers(
    items: list[int],
    handle: Callable[[int], Awaitable[int]],
    workers: int = 3,
    max_queued: int = 2,
) -> PipelineStats:
    queue: asyncio.Queue[int] = asyncio.Queue(maxsize=max_queued)
    stats = PipelineStats()

    async def producer() -> None:
        for item in items:
            await queue.put(item)  # waits while the queue is full: backpressure
            stats.max_queue_size = max(stats.max_queue_size, queue.qsize())

    async def worker() -> None:
        while True:
            item = await queue.get()
            try:
                stats.processed.append(await handle(item))
            except Exception as err:  # one bad item must not kill the worker
                stats.failed.append((item, str(err)))
            finally:
                queue.task_done()  # ALWAYS, or queue.join() never returns

    worker_tasks = [asyncio.create_task(worker()) for _ in range(workers)]
    await producer()
    await queue.join()  # every item has been taken AND marked done
    for task in worker_tasks:
        task.cancel()  # workers loop forever; stop them now that the work is done
    await asyncio.gather(*worker_tasks, return_exceptions=True)
    return stats


# ======================================================================================
# Lock: shared state across an await
# ======================================================================================


@dataclass
class Counter:
    value: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def add_unsafely(self) -> None:
        current = self.value
        await asyncio.sleep(0)  # another task runs here and reads the SAME old value
        self.value = current + 1

    async def add_slowly(self) -> None:
        async with self.lock:  # read-modify-write happens as one step
            current = self.value
            await asyncio.sleep(0)
            self.value = current + 1


async def count_concurrently(n: int, safe: bool) -> int:
    counter = Counter()
    step = counter.add_slowly if safe else counter.add_unsafely
    await asyncio.gather(*(step() for _ in range(n)))
    return counter.value


async def main() -> None:
    items = list(range(10))
    for limit in (1, 3, 10):
        probe = ConcurrencyProbe()
        start = asyncio.get_running_loop().time()
        await fetch_with_limit(items, limit, probe)
        elapsed = asyncio.get_running_loop().time() - start
        print(f"semaphore limit {limit:2}: peak in flight = {probe.peak:2}, took {elapsed:.2f}s")

    async def handle(item: int) -> int:
        await asyncio.sleep(0.01)
        if item == 7:
            raise ValueError("item 7 is corrupt")
        return item * item

    stats = await process_with_workers(items, handle, workers=3, max_queued=2)
    print("queue: processed", sorted(stats.processed))
    print("queue: failed   ", stats.failed, "| max queued =", stats.max_queue_size)

    print("counter without lock:", await count_concurrently(100, safe=False), "(should be 100)")
    print("counter with lock:   ", await count_concurrently(100, safe=True))


if __name__ == "__main__":
    asyncio.run(main())
