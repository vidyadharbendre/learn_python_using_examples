"""
Lesson 5 — Functions
====================

Module 00_basics · Lesson 5 of 8 · Previous: control_flow.py · Next: comprehensions_and_generators.py

What you will learn
-------------------
- Positional parameters, default values, and keyword-only parameters (after ``*``).
- ``*args`` (extra positional → tuple) and ``**kwargs`` (extra keyword → dict).
- The **mutable default argument** pitfall — the #1 Python gotcha — and its fix.
- Functions are objects: pass them in, return them, store them.
- Closures and ``nonlocal``; small anonymous functions with ``lambda``.
- Typing callables with ``collections.abc.Callable``.

Key concepts
------------
signatures · defaults · keyword-only args · closures · higher-order functions

Prerequisites
-------------
- Python 3.11 or newer.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/functions.py

Watch the ``append_bad`` line in the output — the shared list is the lesson.

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k functions

Try it yourself
---------------
1. Write ``make_multiplier(n)`` returning a function that multiplies by ``n``.
2. Make ``make_counter`` accept a ``start`` and ``step``.
3. Call ``apply_discount(100, 10)`` — read the error. Why is that a *good* thing?

Further reading
---------------
- Defining functions:    https://docs.python.org/3/tutorial/controlflow.html#defining-functions
- Default value pitfall: https://docs.python.org/3/tutorial/controlflow.html#default-argument-values
- Functional HOWTO:      https://docs.python.org/3/howto/functional.html
"""

from __future__ import annotations

from collections.abc import Callable


def greet(name: str, greeting: str = "Hello") -> str:
    """Positional parameter plus a parameter with a default value."""
    return f"{greeting}, {name}!"


def apply_discount(price: float, *, percent: float) -> float:
    """Parameters after ``*`` are keyword-only: callers must write ``percent=10``.

    This prevents mix-ups like ``apply_discount(10, 100)``.
    """
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(price * (1 - percent / 100), 2)


def total(*numbers: float) -> float:
    """``*args`` collects any number of positional arguments into a tuple."""
    return sum(numbers)


def build_url(base: str, **params: str) -> str:
    """``**kwargs`` collects keyword arguments into a dict."""
    if not params:
        return base
    query = "&".join(f"{key}={value}" for key, value in sorted(params.items()))
    return f"{base}?{query}"


# --- The mutable default argument pitfall -------------------------------------------


def append_bad(item: int, items: list[int] = []) -> list[int]:  # noqa: B006 (intentional)
    """BUG on purpose: the default list is created ONCE and shared across calls."""
    items.append(item)
    return items


def append_good(item: int, items: list[int] | None = None) -> list[int]:
    """Fix: default to ``None`` and create a fresh list inside the function."""
    if items is None:
        items = []
    items.append(item)
    return items


# --- Functions are objects -----------------------------------------------------------


def make_counter() -> Callable[[], int]:
    """A closure: the inner function remembers ``count`` from the enclosing scope."""
    count = 0

    def increment() -> int:
        nonlocal count
        count += 1
        return count

    return increment


def compose(f: Callable[[int], int], g: Callable[[int], int]) -> Callable[[int], int]:
    """Higher-order function: returns a new function computing ``f(g(x))``."""
    return lambda x: f(g(x))


def apply_to_all(func: Callable[[int], int], values: list[int]) -> list[int]:
    """Pass a function as an argument."""
    return [func(v) for v in values]


def main() -> None:
    print(greet("Ada"), "|", greet("Grace", greeting="Hi"))
    print("discounted:", apply_discount(80.0, percent=25))
    print("total:", total(1, 2, 3.5))
    print("url:", build_url("https://example.com/search", q="python", page="2"))

    print("append_bad :", append_bad(1), append_bad(2))  # surprise: [1, 2] [1, 2]
    print("append_good:", append_good(1), append_good(2))  # [1] [2]

    counter = make_counter()
    print("counter:", counter(), counter(), counter())

    add_one_then_double = compose(lambda x: x * 2, lambda x: x + 1)
    print("compose(5):", add_one_then_double(5))
    print("squares:", apply_to_all(lambda x: x * x, [1, 2, 3]))


if __name__ == "__main__":
    main()
