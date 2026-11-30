"""
Lesson 5 — Threads and Processes: Choosing the Right Kind of Concurrency
========================================================================

Module 06_asyncio_concurrency · Lesson 5 of 6 · Previous: async_patterns.py · Next: concurrency_in_practice.py

Python offers three ways to do several things at once. Which one fits depends on what
your code spends its time doing:

====================  =========================  ======================================
Your code is...       Use                        Why
====================  =========================  ======================================
waiting (I/O), and    ``asyncio``                thousands of waits on one thread,
the libraries are                                very little overhead
async
waiting (I/O), but    **threads**                ``ThreadPoolExecutor`` or
the library is                                   ``asyncio.to_thread``; the waiting
blocking (sync)                                  thread releases the GIL
computing (CPU)       **processes**              ``ProcessPoolExecutor``: each process
                                                 has its own interpreter and GIL, so
                                                 they really run in parallel
====================  =========================  ======================================

The **GIL** (global interpreter lock) lets only one thread run Python bytecode at a
time in a standard CPython process. Threads still help with I/O, because a thread that is
waiting releases the GIL. They don't speed up pure-Python computation; processes do.
(Python 3.13+ has an optional "free-threaded" build without the GIL; this lesson
describes the default build.)

What you will learn
-------------------
- ``concurrent.futures.ThreadPoolExecutor`` and ``executor.map`` for blocking I/O.
- ``asyncio.to_thread``: call a blocking function from async code without freezing the
  event loop (the fix for lesson 1's ``time.sleep`` mistake).
- ``ProcessPoolExecutor`` for CPU-bound work, and its rules: functions and arguments must
  be **picklable** (defined at module top level), and the entry point needs the
  ``if __name__ == "__main__":`` guard.
- **Race conditions** with threads: ``count += 1`` is not atomic. ``threading.Lock`` fixes it.
- Measuring before choosing: ``time.perf_counter``.

Key concepts
------------
GIL · I/O-bound vs CPU-bound · thread pool · process pool · to_thread · pickling ·
race condition · threading.Lock

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/threads_and_processes.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k threads_and_processes

Try it yourself
---------------
1. Time ``count_primes_below`` for 4 chunks with a thread pool and with a process pool.
   Which is faster, and by roughly how much on your machine (``os.cpu_count()``)?
2. Move ``count_primes_below`` *inside* ``main`` and run the process pool again. What error
   do you get, and why?
3. Run ``unsafe_increment`` many times with more threads. Does it always lose updates?
   (It may not on every run: that's what makes race conditions dangerous.)

Further reading
---------------
- concurrent.futures:   https://docs.python.org/3/library/concurrent.futures.html
- asyncio.to_thread:    https://docs.python.org/3/library/asyncio-task.html#running-in-threads
- The GIL, explained:   https://realpython.com/python-gil/
- PEP 703, making the GIL optional: https://peps.python.org/pep-0703/
- multiprocessing programming guidelines:
  https://docs.python.org/3/library/multiprocessing.html#programming-guidelines
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")

# ======================================================================================
# Work functions. Top level on purpose: process pools must pickle them by name.
# ======================================================================================


def blocking_download(url: str, seconds: float = 0.05) -> str:
    """A *sync* library call that blocks (like ``requests.get``)."""
    time.sleep(seconds)  # releases the GIL while waiting
    return f"<html of {url}>"


def count_primes_below(limit: int) -> int:
    """Pure-Python CPU work: holds the GIL the whole time."""
    count = 0
    for n in range(2, limit):
        if all(n % d for d in range(2, int(n**0.5) + 1)):
            count += 1
    return count


def run_in_pool(kind: str, func: Callable[[T], R], items: Iterable[T], workers: int = 4) -> list[R]:
    """Same call shape for both pools: pick the kind that matches the workload."""
    executor: Executor
    if kind == "thread":
        executor = ThreadPoolExecutor(max_workers=workers)
    elif kind == "process":
        executor = ProcessPoolExecutor(max_workers=workers)
    else:
        raise ValueError(f"kind must be 'thread' or 'process', got {kind!r}")
    with executor:  # waits for all work, then shuts the pool down
        return list(executor.map(func, items))  # results in input order


# ======================================================================================
# Blocking code from async code
# ======================================================================================


async def download_all_async(urls: list[str], seconds: float = 0.05) -> list[str]:
    """``to_thread`` runs each blocking call in a worker thread; the loop stays free."""
    return await asyncio.gather(
        *(asyncio.to_thread(blocking_download, url, seconds) for url in urls)
    )


# ======================================================================================
# Race conditions between threads
# ======================================================================================


class SharedCounter:
    def __init__(self) -> None:
        self.value = 0
        self._lock = threading.Lock()

    def unsafe_increment(self, times: int) -> None:
        for _ in range(times):
            current = self.value  # read
            time.sleep(0)  # let another thread run between read and write (makes the race visible)
            self.value = current + 1  # write: may overwrite another thread's update

    def safe_increment(self, times: int) -> None:
        for _ in range(times):
            with self._lock:  # only one thread at a time in here
                current = self.value
                time.sleep(0)
                self.value = current + 1


def hammer(counter_method: Callable[[int], None], threads: int = 4, times: int = 200) -> None:
    workers = [threading.Thread(target=counter_method, args=(times,)) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()


def timed(func: Callable[[], object]) -> float:
    start = time.perf_counter()
    func()
    return time.perf_counter() - start


def main() -> None:
    urls = [f"https://example.com/page/{i}" for i in range(8)]
    print("— I/O-bound: 8 blocking downloads of 0.05s each —")
    print(f"sequential:   {timed(lambda: [blocking_download(u) for u in urls]):.2f}s")
    print(f"thread pool:  {timed(lambda: run_in_pool('thread', blocking_download, urls, 8)):.2f}s")
    print(f"to_thread:    {timed(lambda: asyncio.run(download_all_async(urls))):.2f}s")

    limits = [60_000] * 4
    print(f"\n— CPU-bound: count primes below {limits[0]:,}, 4 times ({os.cpu_count()} CPUs) —")
    print(f"sequential:   {timed(lambda: [count_primes_below(n) for n in limits]):.2f}s")
    print(
        f"thread pool:  {timed(lambda: run_in_pool('thread', count_primes_below, limits)):.2f}s  (GIL: no gain)"
    )
    print(
        f"process pool: {timed(lambda: run_in_pool('process', count_primes_below, limits)):.2f}s  (real parallelism)"
    )

    print("\n— race condition: 4 threads x 200 increments —")
    unsafe, safe = SharedCounter(), SharedCounter()
    hammer(unsafe.unsafe_increment)
    hammer(safe.safe_increment)
    print(f"without lock: {unsafe.value} (expected 800) | with lock: {safe.value}")


if __name__ == "__main__":  # REQUIRED for process pools on macOS and Windows ("spawn")
    main()
