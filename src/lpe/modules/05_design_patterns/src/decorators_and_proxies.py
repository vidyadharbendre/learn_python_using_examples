"""
Lesson 5 — Structural Patterns II: Decorators and Proxies
=========================================================

Module 05_design_patterns · Lesson 5 of 6 · Previous: adapter_and_facade.py · Next: patterns_in_practice.py

Both patterns **wrap** an object (or function) and keep the same interface, so the caller
can't tell the difference. What differs is the *intent*:

- A **decorator** *adds behaviour*: logging, retries, caching, timing.
- A **proxy** *controls access*: permission checks, lazy creation, remote access.

Python has two kinds of "decorator", and this lesson covers both:

1. **Function decorators** (``@retry``): the ``@`` syntax wraps a function in another
   function. ``functools.wraps`` keeps its name and docstring; ``ParamSpec`` keeps its
   signature, so mypy still checks every call.
2. **The object Decorator pattern**: a class that implements ``Repository`` by holding
   another ``Repository`` and adding something. Wrappers stack, like layers of an onion.

What you will learn
-------------------
- Writing ``@logged`` and a configurable ``@retry(times=3, exceptions=...)`` with
  ``functools.wraps``, ``ParamSpec``, and exponential back-off.
- Injecting ``sleep`` so retry tests run instantly (testable code, 03_testing).
- ``CachingRepository`` and ``CountingRepository``: object decorators you can stack.
- ``ReadOnlyProxy`` (access control) and ``LazyRepository`` (create on first use).
- Cache invalidation: why ``CachingRepository.put`` must update the cache.

Key concepts
------------
decorator · wrapper · ``functools.wraps`` · ``ParamSpec`` · retry with back-off · caching ·
proxy · access control · lazy initialisation

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 00_basics/functions.py (closures, ``*args``).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/decorators_and_proxies.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k decorators_and_proxies

Try it yourself
---------------
1. Write ``@timed(log)`` that logs how long each call took (``time.perf_counter``).
2. Add ``max_size`` to ``CachingRepository`` and evict the oldest entry when full.
   Compare with ``functools.lru_cache``: when would you use each?
3. Stack ``ReadOnlyProxy(CachingRepository(slow))``, then swap the order. Does it matter?
4. Why does ``retry`` take ``sleep`` as a parameter instead of calling ``time.sleep``?

Further reading
---------------
- Decorator pattern: https://refactoring.guru/design-patterns/decorator
- Proxy pattern:     https://refactoring.guru/design-patterns/proxy
- PEP 318, decorators for functions: https://peps.python.org/pep-0318/
- functools.wraps:   https://docs.python.org/3/library/functools.html#functools.wraps
- ParamSpec (PEP 612): https://peps.python.org/pep-0612/
- Retries in production: the tenacity library (used in 07_api_clients_resilience),
  https://tenacity.readthedocs.io/
"""

from __future__ import annotations

import functools
import time
from collections.abc import Callable
from typing import ParamSpec, Protocol, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

# ======================================================================================
# FUNCTION DECORATORS
# ======================================================================================


def logged(log: Callable[[str], None] = print) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """``@logged()`` or ``@logged(my_list.append)``: log each call and its result."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)  # copy __name__, __doc__, etc. from func onto wrapper
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            arguments = ", ".join([*map(repr, args), *(f"{k}={v!r}" for k, v in kwargs.items())])
            result = func(*args, **kwargs)
            log(f"{func.__name__}({arguments}) -> {result!r}")
            return result

        return wrapper

    return decorator


def retry(
    times: int = 3,
    exceptions: tuple[type[Exception], ...] = (Exception,),
    base_delay: float = 0.1,
    sleep: Callable[[float], None] = time.sleep,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Retry on the given exceptions, waiting base_delay, 2x, 4x... between attempts.

    A decorator *factory*: ``retry(times=5)`` returns the actual decorator.
    """
    if times < 1:
        raise ValueError("times must be at least 1")

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            for attempt in range(1, times + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions:
                    if attempt == times:
                        raise  # out of attempts: let the caller see the real error
                    sleep(base_delay * 2 ** (attempt - 1))
            raise AssertionError("unreachable")

        return wrapper

    return decorator


# ======================================================================================
# OBJECT DECORATORS: same interface, extra behaviour, stackable
# ======================================================================================


class Repository(Protocol):
    def get(self, key: str) -> str | None: ...
    def put(self, key: str, value: str) -> None: ...


class SlowRepository:
    """Stands in for a database or remote API: every call is 'expensive'."""

    def __init__(self, data: dict[str, str] | None = None) -> None:
        self._data = dict(data or {})
        self.reads = 0

    def get(self, key: str) -> str | None:
        self.reads += 1
        return self._data.get(key)

    def put(self, key: str, value: str) -> None:
        self._data[key] = value


class CachingRepository:
    """Decorator: remembers results so repeated reads skip the inner repository."""

    def __init__(self, inner: Repository) -> None:
        self._inner = inner
        self._cache: dict[str, str | None] = {}

    def get(self, key: str) -> str | None:
        if key not in self._cache:
            self._cache[key] = self._inner.get(key)
        return self._cache[key]

    def put(self, key: str, value: str) -> None:
        self._inner.put(key, value)
        self._cache[key] = value  # keep the cache in step, or reads return stale data

    def clear(self) -> None:
        self._cache.clear()


class CountingRepository:
    """Decorator: counts calls (a tiny metrics layer)."""

    def __init__(self, inner: Repository) -> None:
        self._inner = inner
        self.gets = 0
        self.puts = 0

    def get(self, key: str) -> str | None:
        self.gets += 1
        return self._inner.get(key)

    def put(self, key: str, value: str) -> None:
        self.puts += 1
        self._inner.put(key, value)


# ======================================================================================
# PROXIES: same interface, controlled access
# ======================================================================================


class ReadOnlyProxy:
    """Access control: reads pass through, writes are refused."""

    def __init__(self, inner: Repository) -> None:
        self._inner = inner

    def get(self, key: str) -> str | None:
        return self._inner.get(key)

    def put(self, key: str, value: str) -> None:
        raise PermissionError(f"read-only: cannot write {key!r}")


class LazyRepository:
    """Lazy initialisation: the real (expensive) repository is created on first use."""

    def __init__(self, factory: Callable[[], Repository]) -> None:
        self._factory = factory
        self._real: Repository | None = None

    @property
    def is_loaded(self) -> bool:
        return self._real is not None

    def _target(self) -> Repository:
        if self._real is None:
            self._real = self._factory()
        return self._real

    def get(self, key: str) -> str | None:
        return self._target().get(key)

    def put(self, key: str, value: str) -> None:
        self._target().put(key, value)


def main() -> None:
    print("— Function decorators —")

    @logged()
    def add(a: int, b: int = 0) -> int:
        """Add two numbers."""
        return a + b

    add(2, b=3)
    print("wraps kept the metadata:", add.__name__, "|", add.__doc__)

    attempts: list[int] = []

    @retry(times=3, exceptions=(ConnectionError,), base_delay=0.01)
    def flaky_fetch() -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("timeout")
        return "data"

    print("flaky_fetch ->", flaky_fetch(), f"after {len(attempts)} attempts")

    print("\n— Object decorators (stacked) —")
    slow = SlowRepository({"user:1": "Ada", "user:2": "Lin"})
    counting = CountingRepository(slow)
    repo: Repository = CachingRepository(counting)  # caller just sees a Repository
    for key in ("user:1", "user:1", "user:2", "user:1", "user:404"):
        print(f"get({key!r}) -> {repo.get(key)!r}")
    print(f"5 reads by the caller, {slow.reads} reached the slow repository")

    print("\n— Proxies —")
    read_only = ReadOnlyProxy(slow)
    print("read through proxy:", read_only.get("user:2"))
    try:
        read_only.put("user:2", "Hacker")
    except PermissionError as err:
        print("error:", err)
    lazy = LazyRepository(lambda: SlowRepository({"k": "v"}))
    print(
        "lazy loaded before first use?",
        lazy.is_loaded,
        "| get ->",
        lazy.get("k"),
        "| now?",
        lazy.is_loaded,
    )


if __name__ == "__main__":
    main()
