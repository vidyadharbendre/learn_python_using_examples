"""
Lesson 4 — Async Patterns: Context Managers, Iterators, Retry, and an Async Event Bus
=====================================================================================

Module 06_asyncio_concurrency · Lesson 4 of 6 · Previous: limits_and_queues.py · Next: threads_and_processes.py

Everyday Python has async versions: ``with`` becomes ``async with``, ``for`` becomes
``async for``, and decorators can wrap coroutines. This lesson also revisits two patterns
from 05_design_patterns (retry and the observer) to show what changes when they're async.

What you will learn
-------------------
- **Async context managers** (``async with``): a class with ``__aenter__``/``__aexit__``,
  and the shortcut ``@contextlib.asynccontextmanager``. Used for connections, sessions,
  and locks that must be released even on error.
- **Async generators** (``async def`` + ``yield``) and ``async for``: stream pages of
  results as they arrive, instead of loading everything first.
- **Async comprehensions**: ``[x async for x in stream()]``.
- An **async ``@retry``** decorator: ``ParamSpec`` + ``Awaitable``, back-off with
  ``asyncio.sleep`` (never ``time.sleep``), and an injectable sleep for fast tests.
- An **async event bus**: subscribers run *concurrently*, and a slow one no longer holds
  up the others (the 05 lesson 3 problem).

Key concepts
------------
async with · __aenter__/__aexit__ · asynccontextmanager · async generator · async for ·
async comprehension · async decorator · concurrent subscribers

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3.
- 05_design_patterns/decorators_and_proxies.py (``@retry``) and observer_and_events.py.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/06_asyncio_concurrency/src/async_patterns.py

How to test
-----------
::

    python -m pytest tests/modules/test_06_asyncio_concurrency.py -k async_patterns

Try it yourself
---------------
1. Add a ``max_pages`` argument to ``paginate`` and stop early. Then stop early from the
   *caller* with ``break``. Does the generator's ``finally`` block still run?
2. Give ``AsyncEventBus.publish`` a ``timeout``: a subscriber that takes too long is
   cancelled and reported as an error.
3. Write ``@async_timed(log)`` that logs how long each awaited call took.

Further reading
---------------
- contextlib.asynccontextmanager:
  https://docs.python.org/3/library/contextlib.html#contextlib.asynccontextmanager
- PEP 525, asynchronous generators: https://peps.python.org/pep-0525/
- PEP 492, async/await syntax:     https://peps.python.org/pep-0492/
- PEP 530, async comprehensions:   https://peps.python.org/pep-0530/
"""

from __future__ import annotations

import asyncio
import functools
from collections import defaultdict
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, ParamSpec, Self, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

# ======================================================================================
# ASYNC CONTEXT MANAGERS
# ======================================================================================


@dataclass
class FakeConnectionPool:
    """Tracks open connections so tests can check nothing leaks."""

    open_connections: int = 0
    log: list[str] = field(default_factory=list)


class Connection:
    """The class form: ``__aenter__`` opens, ``__aexit__`` always closes."""

    def __init__(self, pool: FakeConnectionPool, name: str) -> None:
        self._pool = pool
        self.name = name

    async def __aenter__(self) -> Self:
        await asyncio.sleep(0)  # e.g. a network handshake
        self._pool.open_connections += 1
        self._pool.log.append(f"open {self.name}")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._pool.open_connections -= 1
        status = "error" if exc_type else "ok"
        self._pool.log.append(f"close {self.name} ({status})")
        # returning None (falsy) means "don't swallow the exception"

    async def query(self, sql: str) -> list[str]:
        await asyncio.sleep(0)
        if "DROP" in sql.upper():
            raise PermissionError("DROP is not allowed")
        return [f"{self.name}: {sql}"]


@asynccontextmanager
async def transaction(pool: FakeConnectionPool, name: str) -> AsyncGenerator[Connection, None]:
    """The generator form: code before ``yield`` is enter, the ``finally`` is exit."""
    async with Connection(pool, name) as conn:
        pool.log.append("BEGIN")
        try:
            yield conn
        except Exception:
            pool.log.append("ROLLBACK")
            raise
        else:
            pool.log.append("COMMIT")


# ======================================================================================
# ASYNC GENERATORS: stream results page by page
# ======================================================================================

PAGES = [["ada", "lin"], ["sam", "kim"], ["max"]]


async def fetch_page(page: int) -> tuple[list[str], int | None]:
    """A paginated API: returns this page's items and the next page number (or None)."""
    await asyncio.sleep(0.01)
    next_page = page + 1 if page + 1 < len(PAGES) else None
    return PAGES[page], next_page


async def paginate(start: int = 0) -> AsyncIterator[str]:
    """Yield items one at a time; the next page is fetched only when it's needed."""
    page: int | None = start
    while page is not None:
        items, page = await fetch_page(page)
        for item in items:
            yield item


# ======================================================================================
# ASYNC RETRY DECORATOR
# ======================================================================================


def async_retry(
    times: int = 3,
    exceptions: tuple[type[Exception], ...] = (Exception,),
    base_delay: float = 0.1,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Coroutine[Any, Any, R]]]:
    """Like 05's ``@retry``, but it awaits the call and awaits the back-off."""
    if times < 1:
        raise ValueError("times must be at least 1")

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Coroutine[Any, Any, R]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            for attempt in range(1, times + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions:
                    if attempt == times:
                        raise
                    await sleep(base_delay * 2 ** (attempt - 1))  # never time.sleep here
            raise AssertionError("unreachable")

        return wrapper

    return decorator


# ======================================================================================
# ASYNC EVENT BUS: subscribers run concurrently
# ======================================================================================

AsyncHandler = Callable[[Any], Awaitable[None]]


@dataclass(frozen=True)
class HandlerError:
    handler: str
    error: BaseException


class AsyncEventBus:
    def __init__(self) -> None:
        self._handlers: defaultdict[type[Any], list[AsyncHandler]] = defaultdict(list)

    def subscribe(self, event_type: type[Any], handler: AsyncHandler) -> None:
        self._handlers[event_type].append(handler)

    async def publish(self, event: object) -> list[HandlerError]:
        handlers = [h for cls in type(event).__mro__ for h in self._handlers.get(cls, [])]
        # All subscribers wait at the same time; one failure doesn't cancel the others.
        results = await asyncio.gather(*(h(event) for h in handlers), return_exceptions=True)
        return [
            HandlerError(getattr(h, "__qualname__", repr(h)), result)
            for h, result in zip(handlers, results, strict=True)
            if isinstance(result, BaseException)
        ]


@dataclass(frozen=True)
class UserSignedUp:
    email: str


async def main() -> None:
    print("— async context managers —")
    pool = FakeConnectionPool()
    async with transaction(pool, "db1") as conn:
        print(await conn.query("SELECT 1"))
    try:
        async with transaction(pool, "db2") as conn:
            await conn.query("DROP TABLE users")
    except PermissionError as err:
        print("error:", err)
    print("log:", pool.log, "| open connections:", pool.open_connections)

    print("\n— async generators —")
    async for name in paginate():
        print("streamed:", name)
    print("comprehension:", [name.upper() async for name in paginate(start=1)])

    print("\n— async retry —")
    attempts: list[int] = []

    @async_retry(times=3, exceptions=(ConnectionError,), base_delay=0.01)
    async def flaky() -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("timeout")
        return "ok"

    print("flaky ->", await flaky(), f"after {len(attempts)} attempts")

    print("\n— async event bus —")
    bus = AsyncEventBus()
    done: list[str] = []

    async def send_welcome_email(event: UserSignedUp) -> None:
        await asyncio.sleep(0.05)
        done.append(f"email to {event.email}")

    async def add_to_crm(event: UserSignedUp) -> None:
        await asyncio.sleep(0.05)
        done.append(f"crm: {event.email}")

    async def broken_analytics(event: UserSignedUp) -> None:
        raise ConnectionError("analytics down")

    for handler in (send_welcome_email, add_to_crm, broken_analytics):
        bus.subscribe(UserSignedUp, handler)
    loop = asyncio.get_running_loop()
    start = loop.time()
    errors = await bus.publish(UserSignedUp("ada@example.com"))
    print(f"3 subscribers took {loop.time() - start:.2f}s (not 0.10s: they ran concurrently)")
    print("done:", done, "| errors:", [f"{e.handler}: {e.error}" for e in errors])


if __name__ == "__main__":
    asyncio.run(main())
