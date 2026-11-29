"""
Lesson 3 — Core Data Structures: list, tuple, dict, set
=======================================================

Module 00_basics · Lesson 3 of 8 · Previous: strings.py · Next: control_flow.py

What you will learn
-------------------
- When to choose each structure:
    * ``list``  — ordered, mutable sequence (a to-do list).
    * ``tuple`` — ordered, immutable record (a coordinate ``(x, y)``).
    * ``dict``  — key → value lookup; keeps insertion order (Python 3.7+).
    * ``set``   — unique items, fast membership tests, set algebra (``&``, ``|``, ``-``).
- ``collections.Counter`` for counting things.
- Dict and list comprehensions, slicing, and tuple unpacking (``lo, hi = ...``).
- Generic type hints with ``TypeVar`` so functions work for any element type.

Key concepts
------------
mutability · hashability · O(1) lookup · insertion order · unpacking · generics

Note: this file is named ``data_structures`` (not ``collections``) so it never shadows
the standard-library ``collections`` module — a classic beginner bug.

Prerequisites
-------------
- Python 3.11 or newer (``dict | dict`` needs 3.9+).
- Nothing to install: standard library only (``collections``, ``typing``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/data_structures.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k data_structures

Try it yourself
---------------
1. Write ``group_by_length(words) -> dict[int, list[str]]`` (hint: ``dict.setdefault``).
2. ``invert_dict({"a": 1, "b": 1})`` loses data. Write a version returning ``dict[V, list[K]]``.
3. Why can a tuple be a dict key but a list cannot?

Further reading
---------------
- Data structures tutorial: https://docs.python.org/3/tutorial/datastructures.html
- collections module:       https://docs.python.org/3/library/collections.html
- Time complexity table:    https://wiki.python.org/moin/TimeComplexity
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Iterable, Sequence
from typing import TypeVar

T = TypeVar("T")
H = TypeVar("H", bound=Hashable)
K = TypeVar("K", bound=Hashable)
V = TypeVar("V", bound=Hashable)


def unique_preserve_order(items: Iterable[H]) -> list[H]:
    """Remove duplicates but keep first-seen order. Dicts preserve insertion order."""
    return list(dict.fromkeys(items))


def word_frequencies(text: str) -> dict[str, int]:
    """Count words, case-insensitively. ``Counter`` is a dict subclass made for this."""
    return dict(Counter(text.lower().split()))


def top_words(text: str, n: int) -> list[tuple[str, int]]:
    """The ``n`` most common words as (word, count) tuples."""
    return Counter(text.lower().split()).most_common(n)


def invert_dict(mapping: dict[K, V]) -> dict[V, K]:
    """Swap keys and values. Values must be hashable and unique, or later keys win."""
    return {value: key for key, value in mapping.items()}


def merge_dicts(base: dict[str, object], override: dict[str, object]) -> dict[str, object]:
    """``|`` (Python 3.9+) builds a NEW dict; keys in ``override`` win."""
    return base | override


def common_items(a: Iterable[H], b: Iterable[H]) -> set[H]:
    """Set intersection. Sets give O(1) membership checks and fast set algebra."""
    return set(a) & set(b)


def chunk(items: Sequence[T], size: int) -> list[list[T]]:
    """Split a sequence into lists of ``size`` (the last may be shorter) using slicing."""
    if size <= 0:
        raise ValueError("size must be positive")
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def min_max(numbers: Sequence[float]) -> tuple[float, float]:
    """Return two values as a tuple; callers unpack with ``lo, hi = min_max(xs)``."""
    if not numbers:
        raise ValueError("numbers must not be empty")
    return min(numbers), max(numbers)


def main() -> None:
    print("unique:", unique_preserve_order([3, 1, 3, 2, 1]))
    text = "the cat and the hat and the bat"
    print("frequencies:", word_frequencies(text))
    print("top 2:", top_words(text, 2))
    print("inverted:", invert_dict({"a": 1, "b": 2}))
    print("merged:", merge_dicts({"debug": False, "port": 80}, {"port": 8080}))
    print("common:", common_items([1, 2, 3, 4], [3, 4, 5]))
    print("chunks:", chunk([1, 2, 3, 4, 5], 2))
    lo, hi = min_max([4.0, -1.5, 9.25])
    print(f"min={lo} max={hi}")

    # Mutability: lists change in place, tuples cannot.
    point = (3, 4)
    scores = [10, 20]
    scores.append(30)
    print("tuple:", point, "| list after append:", scores)


if __name__ == "__main__":
    main()
