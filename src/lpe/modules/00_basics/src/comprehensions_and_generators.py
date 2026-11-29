"""
Lesson 6 — Comprehensions and Generators
========================================

Module 00_basics · Lesson 6 of 8 · Previous: functions.py · Next: error_handling.py

What you will learn
-------------------
- List, dict, and nested comprehensions — and how to read them left to right.
- Generator functions with ``yield``: values produced lazily, one at a time.
- Infinite generators and how to consume them safely.
- Generator expressions ``(x for x in ...)`` that avoid building big lists in memory.
- The iterator protocol behind every ``for`` loop.

Key concepts
------------
comprehensions · lazy evaluation · ``yield`` · iterators vs iterables · memory efficiency

Prerequisites
-------------
- Python 3.11 or newer.
- Nothing to install: standard library only. (Bonus: explore ``itertools`` afterwards.)
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/comprehensions_and_generators.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k comprehensions

Try it yourself
---------------
1. Replace ``take`` with ``itertools.islice`` and confirm the tests still pass.
2. Write a generator ``countdown(n)`` that yields ``n, n-1, ..., 1``.
3. Call ``list(fibonacci())`` — why must you press Ctrl+C?

Further reading
---------------
- List comprehensions:   https://docs.python.org/3/tutorial/datastructures.html#list-comprehensions
- Generators:            https://docs.python.org/3/tutorial/classes.html#generators
- Generator expressions: https://peps.python.org/pep-0289/
- itertools:             https://docs.python.org/3/library/itertools.html
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator


def squares_of_evens(numbers: Iterable[int]) -> list[int]:
    """List comprehension with a filter: ``[expr for x in xs if cond]``."""
    return [n * n for n in numbers if n % 2 == 0]


def word_lengths(words: Iterable[str]) -> dict[str, int]:
    """Dict comprehension."""
    return {word: len(word) for word in words}


def flatten(nested: Iterable[Iterable[int]]) -> list[int]:
    """Nested comprehension: read the ``for`` clauses left to right like nested loops."""
    return [item for inner in nested for item in inner]


def fibonacci() -> Iterator[int]:
    """An infinite generator. ``yield`` produces one value at a time, on demand."""
    a, b = 0, 1
    while True:
        yield a
        a, b = b, a + b


def take(n: int, iterable: Iterable[int]) -> list[int]:
    """Consume at most ``n`` items — safe even for infinite generators."""
    result: list[int] = []
    for item in iterable:
        if len(result) >= n:
            break
        result.append(item)
    return result


def running_total(numbers: Iterable[float]) -> Iterator[float]:
    """A generator that transforms a stream without building a full list in memory."""
    total = 0.0
    for n in numbers:
        total += n
        yield total


def sum_of_squares(limit: int) -> int:
    """Generator expression (round brackets) — no intermediate list is built."""
    return sum(n * n for n in range(limit))


def main() -> None:
    print("squares of evens:", squares_of_evens(range(10)))
    print("word lengths:", word_lengths(["python", "is", "fun"]))
    print("flatten:", flatten([[1, 2], [3], [], [4, 5]]))
    print("first 10 fibonacci:", take(10, fibonacci()))
    print("running total:", list(running_total([5, 10, -3])))
    print("sum of squares < 1_000_000:", sum_of_squares(1_000_000))


if __name__ == "__main__":
    main()
