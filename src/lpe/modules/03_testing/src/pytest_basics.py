"""
Lesson 1 — pytest Basics: assert, raises, approx, and the AAA pattern
=====================================================================

Module 03_testing · Lesson 1 of 6 · Next: fixtures_and_setup.py

In this module the **tests are the lesson**. This file is the small piece of code under
test; the techniques live in its partner test file. Read them side by side:

    code:  src/lpe/modules/03_testing/src/pytest_basics.py        (this file)
    tests: tests/modules/03_testing/test_pytest_basics.py         (the lesson)

What you will learn
-------------------
- How pytest finds tests: files named ``test_*.py``, functions named ``test_*``,
  classes named ``Test*`` (no ``__init__``).
- Plain ``assert`` statements, and how pytest explains a failure (assertion rewriting).
- The **Arrange / Act / Assert** (AAA) shape that keeps every test readable.
- ``pytest.raises`` (with ``match=``) to test that errors happen, and happen correctly.
- ``pytest.approx`` because ``0.1 + 0.2 != 0.3`` in floating point.
- One behaviour per test, and test names that read like a specification.

Key concepts
------------
test discovery · assertion rewriting · AAA · expected exceptions · float comparison

Prerequisites
-------------
- Python 3.11 or newer. Modules 00_basics (functions, exceptions) and 02_solid.
- **pytest** (already in the dev extras). Check with ``python -m pytest --version``.
  If missing, from the repo root: ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/03_testing/src/pytest_basics.py

How to test
-----------
::

    python -m pytest tests/modules/03_testing/test_pytest_basics.py -v
    python -m pytest tests/modules/03_testing/test_pytest_basics.py -k split_bill

Useful flags: ``-v`` (verbose names), ``-x`` (stop at first failure), ``-s`` (show print
output), ``--lf`` (re-run only last failures), ``-vv`` (longer assertion diffs).

Try it yourself
---------------
1. Break ``apply_discount`` on purpose (e.g. drop the ``round``). Run the tests and read
   pytest's failure report: which values does it show you?
2. Write a test proving ``split_bill(0.05, 3)`` gives ``[0.02, 0.02, 0.01]``.
3. Change a ``pytest.raises(..., match=...)`` pattern so it no longer matches. What error
   does pytest give? Why is ``match`` worth using?

Further reading
---------------
- pytest getting started:      https://docs.pytest.org/en/stable/getting-started.html
- How to write assertions:     https://docs.pytest.org/en/stable/how-to/assert.html
- pytest.approx reference:     https://docs.pytest.org/en/stable/reference/reference.html#pytest-approx
- Floating point pitfalls:     https://docs.python.org/3/tutorial/floatingpoint.html
- Arrange-Act-Assert:          https://automationpanda.com/2020/07/07/arrange-act-assert-a-pattern-for-writing-good-tests/
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_MONEY = re.compile(r"^\$?(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?$")


def apply_discount(price: float, percent: float) -> float:
    """Return ``price`` after a ``percent`` discount, rounded to cents."""
    if price < 0:
        raise ValueError("price cannot be negative")
    if not 0 <= percent <= 100:
        raise ValueError(f"percent must be between 0 and 100, got {percent}")
    return round(price * (1 - percent / 100), 2)


def parse_money(text: str) -> float:
    """Parse ``"$1,234.50"``, ``"1234.5"`` or ``"  12 "`` into a float."""
    cleaned = text.strip()
    if not _MONEY.match(cleaned):
        raise ValueError(f"not a money amount: {text!r}")
    return float(cleaned.lstrip("$").replace(",", ""))


def average(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("cannot average an empty sequence")
    return sum(values) / len(values)


def split_bill(total: float, people: int) -> list[float]:
    """Split ``total`` into shares that add up to exactly ``total`` cents.

    The first shares absorb the leftover cents: 10.00 / 3 -> [3.34, 3.33, 3.33].
    """
    if people < 1:
        raise ValueError("need at least one person")
    if total < 0:
        raise ValueError("total cannot be negative")
    base, leftover = divmod(round(total * 100), people)
    return [(base + (1 if i < leftover else 0)) / 100 for i in range(people)]


def main() -> None:
    print("apply_discount(80, 25) ->", apply_discount(80, 25))
    print("parse_money('$1,234.50') ->", parse_money("$1,234.50"))
    print("average([2, 4, 9]) ->", average([2, 4, 9]))
    shares = split_bill(10.00, 3)
    print("split_bill(10.00, 3) ->", shares, "| sum:", sum(shares))
    print("0.1 + 0.2 == 0.3 ->", 0.1 + 0.2 == 0.3, "(that's why tests use pytest.approx)")


if __name__ == "__main__":
    main()
