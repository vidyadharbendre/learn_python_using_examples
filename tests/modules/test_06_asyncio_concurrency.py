"""Tests for module 06_asyncio_concurrency.

``async def test_...`` functions run on an event loop automatically: pyproject.toml sets
``asyncio_mode = "auto"`` for pytest-asyncio.

Concurrency tests are easy to make flaky. These tests prefer **counting** (peak tasks in
flight, number of attempts, which tasks were cancelled) over measuring wall-clock time.
Where timing *is* the point, the bounds are generous, so a slow CI machine still passes.

Run all:        python -m pytest tests/modules/test_06_asyncio_concurrency.py
Run one lesson: python -m pytest tests/modules/test_06_asyncio_concurrency.py -k async_patterns
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import math
import subprocess
import sys
import time
from collections.abc import Callable, Coroutine
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "lpe"
    / "modules"
    / "06_asyncio_concurrency"
    / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"aio_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # @dataclass needs the module registered
    spec.loader.exec_module(module)
    return module


def import_lesson_for_processes(name: str) -> ModuleType:
    """Process pools pickle functions *by module name*, and the child process re-imports
    that module. A path-loaded "aio_..." module can't be re-imported, so this lesson is
    imported under its real name from a directory on sys.path (children inherit it)."""
    if str(LESSONS_DIR) not in sys.path:
        sys.path.insert(0, str(LESSONS_DIR))
    return importlib.import_module(name)


basics = load_lesson("async_basics")
tasks = load_lesson("tasks_and_taskgroups")
limits = load_lesson("limits_and_queues")
patterns = load_lesson("async_patterns")
pools = import_lesson_for_processes("threads_and_processes")
practice = load_lesson("concurrency_in_practice")


async def no_sleep(_seconds: float) -> None:
    """Injected in place of asyncio.sleep: back-off without waiting."""


# --- 1. async basics --------------------------------------------------------------------


async def test_async_basics_fetch_price() -> None:
    assert await basics.fetch_price("AAPL", latency=0) == Decimal("190.10")
    with pytest.raises(KeyError, match="NOPE"):
        await basics.fetch_price("NOPE", latency=0)


async def test_async_basics_gather_keeps_argument_order() -> None:
    symbols = ["GOOG", "AAPL", "MSFT"]
    assert list(await basics.fetch_all_concurrently(symbols)) == symbols
    assert await basics.fetch_all_concurrently(symbols) == await basics.fetch_all_sequentially(
        symbols
    )


async def test_async_basics_concurrent_is_faster_than_sequential() -> None:
    symbols = list(basics.PRICES)  # 3 x 0.1s of waiting
    start = time.perf_counter()
    await basics.fetch_all_concurrently(symbols)
    concurrent = time.perf_counter() - start
    assert concurrent < 0.25  # sequential would be >= 0.3s


async def test_async_basics_calling_without_await_does_not_run() -> None:
    coroutine = basics.fetch_price("AAPL", latency=0)
    assert asyncio.iscoroutine(coroutine)
    assert await coroutine == Decimal("190.10")  # await it, or Python warns at exit


async def test_async_basics_create_task() -> None:
    assert await basics.start_now_await_later() == (Decimal("410.55"), "report ready")


async def test_async_basics_blocking_call_defeats_concurrency() -> None:
    elapsed = await basics.blocking_mistake(n=3, delay=0.02)
    assert elapsed >= 3 * 0.02  # the three 'concurrent' sleeps ran one after another


# --- 2. tasks and task groups ---------------------------------------------------------


def job(name: str, seconds: float = 0.0, fail: bool = False) -> Any:
    return tasks.Job(name, seconds, fail)


async def test_tasks_and_taskgroups_all_succeed() -> None:
    tracker = tasks.Tracker()
    result = await tasks.run_group([job("a", 0.01), job("b")], tracker)
    assert result == ["a done", "b done"]
    assert sorted(tracker.finished) == ["a", "b"]


async def test_tasks_and_taskgroups_failure_cancels_siblings() -> None:
    tracker = tasks.Tracker()
    with pytest.raises(ExceptionGroup) as excinfo:
        await tasks.run_group([job("slow", 1.0), job("bad", 0.01, fail=True)], tracker)
    assert excinfo.group_contains(tasks.JobFailed)
    assert tracker.cancelled == ["slow"]
    assert tracker.finished == []


async def test_tasks_and_taskgroups_except_star_reports_every_failure() -> None:
    tracker = tasks.Tracker()
    jobs = [job("x", 0.01, fail=True), job("y", 0.01, fail=True)]
    results, errors = await tasks.run_group_reporting_errors(jobs, tracker)
    assert results == []
    assert sorted(errors) == ["x failed", "y failed"]  # both, not just the first


async def test_tasks_and_taskgroups_gather_settles_everything() -> None:
    tracker = tasks.Tracker()
    outcome = await tasks.run_all_settled([job("ok", 0.01), job("bad", fail=True)], tracker)
    assert outcome == {"ok": "ok done", "bad": "error: bad failed"}
    assert tracker.cancelled == []  # unlike TaskGroup, nothing was cancelled


async def test_tasks_and_taskgroups_timeout_cancels_the_job() -> None:
    tracker = tasks.Tracker()
    message = await tasks.with_deadline(job("slow", 5.0), 0.02, tracker)
    assert message == "slow timed out after 0.02s"
    assert tracker.cancelled == ["slow"]
    assert await tasks.with_deadline(job("fast"), 1.0, tasks.Tracker()) == "fast done"


async def test_tasks_and_taskgroups_cancelled_worker_cleans_up() -> None:
    worker = tasks.Worker()
    assert await tasks.cancel_after(worker, 0.03) is True
    assert worker.cleaned_up
    assert worker.ticks >= 1


async def test_tasks_and_taskgroups_as_completed_is_finishing_order() -> None:
    jobs = [job("slow", 0.06), job("fast", 0.0), job("medium", 0.03)]
    order = await tasks.in_finishing_order(jobs, tasks.Tracker())
    assert order == ["fast done", "medium done", "slow done"]


# --- 3. limits and queues -------------------------------------------------------------


@pytest.mark.parametrize("limit", [1, 3, 10])
async def test_limits_and_queues_semaphore_caps_concurrency(limit: int) -> None:
    probe = limits.ConcurrencyProbe()
    results = await limits.fetch_with_limit(list(range(10)), limit, probe, seconds=0.005)
    assert results == [i * 10 for i in range(10)]
    assert probe.peak == limit
    assert probe.current == 0


async def test_limits_and_queues_workers_process_everything_and_isolate_failures() -> None:
    probe = limits.ConcurrencyProbe()

    async def handle(item: int) -> int:
        await probe.track(0.005)
        if item % 4 == 0:
            raise ValueError(f"bad {item}")
        return item

    stats = await limits.process_with_workers(list(range(12)), handle, workers=3, max_queued=2)
    assert sorted(stats.processed) == [i for i in range(12) if i % 4]
    assert sorted(item for item, _ in stats.failed) == [0, 4, 8]
    assert probe.peak <= 3  # the worker count IS the concurrency limit
    assert stats.max_queue_size <= 2  # backpressure: the queue never grew past maxsize


async def test_limits_and_queues_workers_are_stopped_afterwards() -> None:
    async def handle(item: int) -> int:
        return item

    before = len(asyncio.all_tasks())
    await limits.process_with_workers([1, 2, 3], handle, workers=4)
    assert len(asyncio.all_tasks()) == before  # no leaked worker tasks


async def test_limits_and_queues_lock_prevents_lost_updates() -> None:
    assert await limits.count_concurrently(50, safe=True) == 50
    assert await limits.count_concurrently(50, safe=False) < 50  # updates were lost


# --- 4. async patterns ----------------------------------------------------------------


async def test_async_patterns_context_manager_commits_and_closes() -> None:
    pool = patterns.FakeConnectionPool()
    async with patterns.transaction(pool, "db") as conn:
        assert pool.open_connections == 1
        assert await conn.query("SELECT 1") == ["db: SELECT 1"]
    assert pool.open_connections == 0
    assert pool.log == ["open db", "BEGIN", "COMMIT", "close db (ok)"]


async def test_async_patterns_context_manager_rolls_back_on_error() -> None:
    pool = patterns.FakeConnectionPool()
    with pytest.raises(PermissionError):
        async with patterns.transaction(pool, "db") as conn:
            await conn.query("drop table users")
    assert pool.open_connections == 0  # closed even though the block raised
    assert pool.log == ["open db", "BEGIN", "ROLLBACK", "close db (error)"]


async def test_async_patterns_paginate_streams_all_pages() -> None:
    assert [name async for name in patterns.paginate()] == ["ada", "lin", "sam", "kim", "max"]
    assert [name async for name in patterns.paginate(start=2)] == ["max"]


async def test_async_patterns_paginate_is_lazy(monkeypatch: pytest.MonkeyPatch) -> None:
    pages_fetched: list[int] = []
    real_fetch = patterns.fetch_page

    async def counting_fetch(page: int) -> Any:
        pages_fetched.append(page)
        return await real_fetch(page)

    monkeypatch.setattr(patterns, "fetch_page", counting_fetch)
    stream = patterns.paginate()
    first = await anext(stream)
    await stream.aclose()
    assert first == "ada"
    assert pages_fetched == [0]  # later pages were never requested


# Path-loaded lessons are untyped to mypy; give the decorator factory a type.
AsyncDecorator = Callable[[Callable[..., Any]], Callable[..., Coroutine[Any, Any, Any]]]
async_retry: Callable[..., AsyncDecorator] = patterns.async_retry


async def test_async_patterns_retry_backs_off_then_succeeds() -> None:
    delays: list[float] = []
    calls: list[int] = []

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    @async_retry(times=4, exceptions=(ConnectionError,), base_delay=0.5, sleep=record_sleep)
    async def flaky() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError
        return "ok"

    assert await flaky() == "ok"
    assert delays == [0.5, 1.0]
    assert flaky.__name__ == "flaky"


async def test_async_patterns_retry_gives_up_and_skips_other_errors() -> None:
    calls: list[str] = []

    @async_retry(times=2, exceptions=(ConnectionError,), sleep=no_sleep)
    async def down(kind: str) -> None:
        calls.append(kind)
        raise ConnectionError if kind == "network" else KeyError(kind)

    with pytest.raises(ConnectionError):
        await down("network")
    with pytest.raises(KeyError):
        await down("bug")
    assert calls == ["network", "network", "bug"]  # 2 attempts, then 1 (no retry for bugs)
    with pytest.raises(ValueError, match="at least 1"):
        async_retry(times=0)


async def test_async_patterns_event_bus_runs_subscribers_concurrently() -> None:
    bus = patterns.AsyncEventBus()
    probe = limits.ConcurrencyProbe()
    received: list[str] = []

    async def slow_subscriber(event: Any) -> None:
        await probe.track(0.02)
        received.append(event.email)

    async def broken(event: Any) -> None:
        raise RuntimeError("boom")

    for handler in (slow_subscriber, slow_subscriber, broken):
        bus.subscribe(patterns.UserSignedUp, handler)
    errors = await bus.publish(patterns.UserSignedUp("a@x"))

    assert received == ["a@x", "a@x"]  # the failure didn't stop the others
    assert probe.peak == 2  # both slow subscribers were waiting at the same time
    assert [type(e.error) for e in errors] == [RuntimeError]


# --- 5. threads and processes ---------------------------------------------------------


def test_threads_and_processes_thread_pool_overlaps_blocking_io() -> None:
    urls = [f"u{i}" for i in range(6)]
    start = time.perf_counter()
    pages = pools.run_in_pool("thread", pools.blocking_download, urls, workers=6)
    elapsed = time.perf_counter() - start
    assert pages == [f"<html of u{i}>" for i in range(6)]  # input order kept
    assert elapsed < 6 * 0.05 * 0.7  # well under the 0.3s sequential time


def test_threads_and_processes_process_pool_returns_results_in_order() -> None:
    limits_ = [10, 100, 1000]
    assert pools.run_in_pool("process", pools.count_primes_below, limits_, workers=2) == [
        4,
        25,
        168,
    ]


def test_threads_and_processes_count_primes() -> None:
    assert [pools.count_primes_below(n) for n in (2, 3, 10, 30)] == [0, 1, 4, 10]
    assert pools.count_primes_below(1000) == sum(
        1 for n in range(2, 1000) if all(n % d for d in range(2, math.isqrt(n) + 1))
    )


def test_threads_and_processes_rejects_unknown_pool_kind() -> None:
    with pytest.raises(ValueError, match="'thread' or 'process'"):
        pools.run_in_pool("fiber", str, [1])


async def test_threads_and_processes_to_thread_keeps_loop_free() -> None:
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.005)
            ticks += 1

    ticking = asyncio.create_task(ticker())
    pages = await pools.download_all_async(["a", "b"], seconds=0.05)
    ticking.cancel()
    assert pages == ["<html of a>", "<html of b>"]
    assert ticks >= 3  # the loop kept running other tasks while the threads blocked


def test_threads_and_processes_lock_keeps_counter_correct() -> None:
    safe = pools.SharedCounter()
    pools.hammer(safe.safe_increment, threads=4, times=100)
    assert safe.value == 400

    unsafe = pools.SharedCounter()
    pools.hammer(unsafe.unsafe_increment, threads=4, times=100)
    assert unsafe.value <= 400  # usually far less; a race is not guaranteed to show


# --- 6. concurrency in practice -------------------------------------------------------


def fetcher(transport: Any, **policy: Any) -> Any:
    return practice.ConcurrentFetcher(transport, practice.FetchPolicy(**policy), sleep=no_sleep)


async def test_concurrency_in_practice_respects_the_in_flight_limit() -> None:
    transport = practice.FakeTransport(default_latency=0.005)
    report = await fetcher(transport, max_in_flight=3).fetch_all([f"/p/{i}" for i in range(12)])
    assert len(report.succeeded) == 12
    assert transport.peak_in_flight == 3
    assert transport.in_flight == 0


async def test_concurrency_in_practice_retries_transient_errors() -> None:
    transport = practice.FakeTransport(script={"/p": ["503", "503", 0.0]}, default_latency=0)
    result = await fetcher(transport, max_attempts=3).fetch_one("/p")
    assert (result.ok, result.attempts) == (True, 3)
    assert result.body == "<product page /p>"


async def test_concurrency_in_practice_gives_up_after_max_attempts() -> None:
    transport = practice.FakeTransport(script={"/p": ["503"]}, default_latency=0)
    result = await fetcher(transport, max_attempts=3).fetch_one("/p")
    assert (result.ok, result.attempts) == (False, 3)
    assert "503" in result.error
    assert transport.calls["/p"] == 3


async def test_concurrency_in_practice_never_retries_permanent_errors() -> None:
    transport = practice.FakeTransport(script={"/p": ["404"]})
    result = await fetcher(transport, max_attempts=5).fetch_one("/p")
    assert (result.ok, result.attempts) == (False, 1)
    assert transport.calls["/p"] == 1


async def test_concurrency_in_practice_timeout_rescues_a_hung_request() -> None:
    transport = practice.FakeTransport(script={"/p": ["hang", 0.0]})
    result = await fetcher(transport, attempt_timeout=0.02).fetch_one("/p")
    assert (result.ok, result.attempts) == (True, 2)

    always_hangs = practice.FakeTransport(script={"/p": ["hang"]})
    result = await fetcher(always_hangs, attempt_timeout=0.01, max_attempts=2).fetch_one("/p")
    assert not result.ok and "timed out" in result.error


async def test_concurrency_in_practice_batch_report_with_partial_failure() -> None:
    transport = practice.demo_transport()
    paths = [f"/products/{i}" for i in range(20)]
    report = await fetcher(transport, max_in_flight=5, attempt_timeout=0.1).fetch_all(paths)

    assert [r.path for r in report.results] == paths  # results in input order
    assert sorted(r.path for r in report.failed) == ["/products/15", "/products/7"]
    assert report.summary().startswith("18/20 ok, 2 failed, 3 needed retries")


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "lesson", [basics, tasks, limits, patterns, practice], ids=lambda m: m.__name__
)
async def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    await lesson.main()
    assert capsys.readouterr().out.strip()


def test_lesson_demo_runs_threads_and_processes() -> None:
    """Run this demo as a real script, in its own interpreter, because:

    - its ``main()`` calls ``asyncio.run()``, which would replace the event loop that
      pytest-asyncio manages in this process (and leave that loop unclosed), and
    - it exercises the ``if __name__ == "__main__":`` guard that process pools need.
    """
    script = LESSONS_DIR / "threads_and_processes.py"
    completed = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, timeout=120, check=True
    )
    assert "with lock: 800" in completed.stdout
