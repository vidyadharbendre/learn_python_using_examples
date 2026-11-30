"""
Lesson 2 — Tasks, TaskGroups, Timeouts, and Cancellation
========================================================

Module 06_asyncio_concurrency · Lesson 2 of 6 · Previous: async_basics.py · Next: limits_and_queues.py

Starting concurrent work is easy. The hard parts are what happens when things go
wrong: one task fails, a task takes too long, or the user gives up and you need to stop
everything cleanly. Python 3.11 added two tools for this: ``asyncio.TaskGroup`` and
``asyncio.timeout``.

What you will learn
-------------------
- ``async with asyncio.TaskGroup() as tg``: **structured concurrency**. Every task started
  in the block is finished (or cancelled) when the block ends; none can leak.
- When one task in a group fails, the others are **cancelled**, and all failures are
  raised together as an ``ExceptionGroup``, handled with ``except*``.
- ``gather(..., return_exceptions=True)`` for "run everything, report each result".
- ``asyncio.timeout(seconds)`` to bound a block of work, raising ``TimeoutError``.
- **Cancellation**: ``task.cancel()`` raises ``CancelledError`` *inside* the task at its
  next ``await``. Use ``try/finally`` to clean up, and re-raise; don't swallow it.
- ``asyncio.as_completed``: handle results in the order they finish.

Key concepts
------------
structured concurrency · TaskGroup · ExceptionGroup · except* · timeout · cancellation ·
cleanup with finally · as_completed

Prerequisites
-------------
- Python 3.11 or newer (``TaskGroup``, ``asyncio.timeout``, ``except*``). Lesson 1.
- 00_basics/error_handling.py (try/except/finally).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/tasks_and_taskgroups.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k tasks_and_taskgroups

Try it yourself
---------------
1. In ``run_group``, make two jobs fail with different exception types. Add a separate
   ``except*`` branch for each and print which jobs raised what.
2. Write ``first_success(coros)``: return the first result that doesn't raise, and cancel
   the rest. (Hint: ``as_completed`` plus cancelling the leftover tasks.)
3. Remove ``raise`` from the ``except asyncio.CancelledError`` block in ``Worker.run``.
   What goes wrong when you cancel it inside a ``TaskGroup``?

Further reading
---------------
- Task groups:        https://docs.python.org/3/library/asyncio-task.html#task-groups
- Timeouts:           https://docs.python.org/3/library/asyncio-task.html#timeouts
- Cancellation:       https://docs.python.org/3/library/asyncio-task.html#task-cancellation
- PEP 654, exception groups and except*: https://peps.python.org/pep-0654/
- Nathaniel J. Smith, "Notes on structured concurrency":
  https://vorpus.org/blog/notes-on-structured-concurrency-or-go-statement-considered-harmful/
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Job:
    name: str
    seconds: float
    fail: bool = False


class JobFailed(Exception):
    pass


@dataclass
class Tracker:
    """Records what happened to each job, so we can *see* cancellation."""

    finished: list[str] = field(default_factory=list)
    cancelled: list[str] = field(default_factory=list)


async def run_job(job: Job, tracker: Tracker) -> str:
    try:
        await asyncio.sleep(job.seconds)
        if job.fail:
            raise JobFailed(f"{job.name} failed")
        tracker.finished.append(job.name)
        return f"{job.name} done"
    except asyncio.CancelledError:
        tracker.cancelled.append(job.name)
        raise  # ALWAYS re-raise: swallowing it breaks TaskGroup, timeout, and shutdown


# ======================================================================================
# TaskGroup: all-or-nothing, nothing leaks
# ======================================================================================


async def run_group(jobs: list[Job], tracker: Tracker) -> list[str]:
    """Run all jobs; if any fails, the rest are cancelled and the error propagates."""
    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(run_job(job, tracker), name=job.name) for job in jobs]
    # Leaving the block means every task has finished (or the block raised).
    return [task.result() for task in tasks]


async def run_group_reporting_errors(
    jobs: list[Job], tracker: Tracker
) -> tuple[list[str], list[str]]:
    """Catch the ExceptionGroup a TaskGroup raises and turn it into readable messages."""
    errors: list[str] = []
    try:
        return await run_group(jobs, tracker), errors
    except* JobFailed as group:  # ``except*`` matches exceptions *inside* the group
        # ``return`` isn't allowed inside ``except*`` (other branches may still need to
        # run), so record the errors here and return after the try statement.
        errors.extend(str(err) for err in group.exceptions)
    return [], errors


# ======================================================================================
# gather(return_exceptions=True): run everything, inspect each outcome
# ======================================================================================


async def run_all_settled(jobs: list[Job], tracker: Tracker) -> dict[str, str]:
    results = await asyncio.gather(*(run_job(j, tracker) for j in jobs), return_exceptions=True)
    return {
        job.name: (f"error: {result}" if isinstance(result, BaseException) else result)
        for job, result in zip(jobs, results, strict=True)
    }


# ======================================================================================
# Timeouts and cancellation
# ======================================================================================


async def with_deadline(job: Job, seconds: float, tracker: Tracker) -> str:
    """Give up after ``seconds``. The job is cancelled; we turn that into a clear result."""
    try:
        async with asyncio.timeout(seconds):
            return await run_job(job, tracker)
    except TimeoutError:
        return f"{job.name} timed out after {seconds}s"


@dataclass
class Worker:
    """A long-running loop that cleans up when cancelled."""

    ticks: int = 0
    cleaned_up: bool = False

    async def run(self, interval: float = 0.01) -> None:
        try:
            while True:
                await asyncio.sleep(interval)  # cancellation is delivered at an await
                self.ticks += 1
        except asyncio.CancelledError:
            # optional: react specifically to cancellation (log, save progress, ...)
            raise
        finally:
            self.cleaned_up = True  # runs on success, error, AND cancellation


async def cancel_after(worker: Worker, seconds: float) -> bool:
    task = asyncio.create_task(worker.run())
    await asyncio.sleep(seconds)
    task.cancel()
    # Wait for it to finish cleaning up. We asked for this cancellation, so the
    # CancelledError that ``await task`` raises is expected: suppress just that one.
    with contextlib.suppress(asyncio.CancelledError):
        await task
    return task.cancelled()


async def in_finishing_order(jobs: list[Job], tracker: Tracker) -> list[str]:
    """``as_completed`` yields awaitables in the order they finish, fastest first."""
    return [
        await next_done for next_done in asyncio.as_completed([run_job(j, tracker) for j in jobs])
    ]


async def main() -> None:
    ok_jobs = [Job("fetch-users", 0.03), Job("fetch-orders", 0.01), Job("fetch-stock", 0.02)]

    tracker = Tracker()
    print("TaskGroup, all succeed:", await run_group(ok_jobs, tracker))

    tracker = Tracker()
    failing = [Job("slow-a", 0.2), Job("broken", 0.01, fail=True), Job("slow-b", 0.2)]
    results, errors = await run_group_reporting_errors(failing, tracker)
    print("TaskGroup, one fails: errors =", errors, "| cancelled =", sorted(tracker.cancelled))

    tracker = Tracker()
    print("gather(return_exceptions=True):", await run_all_settled(failing[:2], tracker))

    tracker = Tracker()
    print(
        "timeout:",
        await with_deadline(Job("slow-report", 1.0), 0.05, tracker),
        "| cancelled =",
        tracker.cancelled,
    )

    worker = Worker()
    was_cancelled = await cancel_after(worker, 0.05)
    print(
        f"worker: cancelled={was_cancelled}, ticks={worker.ticks}, cleaned_up={worker.cleaned_up}"
    )

    print("as_completed:", await in_finishing_order(ok_jobs, Tracker()))


if __name__ == "__main__":
    asyncio.run(main())
