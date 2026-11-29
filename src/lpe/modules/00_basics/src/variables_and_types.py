"""
Lesson 1 — Variables and Built-in Types
=======================================

Module 00_basics · Lesson 1 of 8 · Next: strings.py

What you will learn
-------------------
- A variable is a *name* bound to an object; the object carries the type, not the name.
- The core built-in types: ``int``, ``float``, ``str``, ``bool``, ``None``, ``list``, ``dict``.
- Truthiness: which values count as ``False`` in an ``if`` statement.
- Why ``0.1 + 0.2 != 0.3`` and how to compare floats safely with ``math.isclose``.
- ``/`` (true division) vs ``//`` (floor division) vs ``%`` (remainder).
- ``==`` (equal value) vs ``is`` (same object) — and why ``is`` is only for ``None``.

Key concepts
------------
dynamic typing · type hints · truthy / falsy · floating-point rounding · identity vs equality

Prerequisites
-------------
- Python 3.11 or newer (check with ``python --version``).
- Nothing to install: this file uses only the standard library (``math``).
- To run the tests, install the dev tools once from the repo root::

      python -m venv .venv && source .venv/bin/activate
      pip install -e ".[dev]"

How to run
----------
From the repository root::

    python src/lpe/modules/00_basics/src/variables_and_types.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k variables

Try it yourself
---------------
1. Add ``is_even(n: int) -> bool`` and a test for it.
2. Predict the output of ``bool("False")`` before running it. Why is it ``True``?
3. Why does ``integer_division(-7, 2)`` return ``(-4, 1)`` and not ``(-3, -1)``?

Further reading
---------------
- Built-in types:      https://docs.python.org/3/library/stdtypes.html
- Truth value testing: https://docs.python.org/3/library/stdtypes.html#truth-value-testing
- Floating point:      https://docs.python.org/3/tutorial/floatingpoint.html
- math.isclose:        https://docs.python.org/3/library/math.html#math.isclose
"""

from __future__ import annotations

import math


def describe(value: object) -> str:
    """Return a human-readable description of a value and its type.

    >>> describe(42)
    '42 is int'
    >>> describe("hi")
    "'hi' is str"
    """
    return f"{value!r} is {type(value).__name__}"


def is_truthy(value: object) -> bool:
    """Every Python object is truthy or falsy.

    Falsy values: None, False, 0, 0.0, "", [], {}, set(), (). Everything else is truthy.
    """
    return bool(value)


def floats_equal(a: float, b: float, *, rel_tol: float = 1e-9) -> bool:
    """Compare floats safely. ``0.1 + 0.2 == 0.3`` is False because of binary rounding."""
    return math.isclose(a, b, rel_tol=rel_tol)


def celsius_to_fahrenheit(celsius: float) -> float:
    """Arithmetic with ints and floats mixes freely; the result here is always a float."""
    return celsius * 9 / 5 + 32


def integer_division(a: int, b: int) -> tuple[int, int]:
    """``//`` is floor division and ``%`` is the remainder. ``divmod`` returns both."""
    return divmod(a, b)


def same_object(a: object, b: object) -> bool:
    """``is`` checks identity (same object in memory); ``==`` checks equal value.

    Use ``is`` only for singletons such as ``None``: ``if x is None``.
    """
    return a is b


def main() -> None:
    for value in (42, 3.14, "text", True, None, [1, 2], {"a": 1}):
        print(describe(value), "| truthy:", is_truthy(value))

    print("0.1 + 0.2 == 0.3       ->", 0.1 + 0.2 == 0.3)
    print("floats_equal(0.1+0.2,…) ->", floats_equal(0.1 + 0.2, 0.3))
    print("37°C in °F             ->", celsius_to_fahrenheit(37))
    print("divmod(17, 5)          ->", integer_division(17, 5))

    a = [1, 2, 3]
    b = [1, 2, 3]
    print("a == b ->", a == b, "| a is b ->", same_object(a, b))


if __name__ == "__main__":
    main()
