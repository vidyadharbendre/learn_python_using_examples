"""
Lesson 6 — Test-Driven Development and Coverage: Roman Numerals
===============================================================

Module 03_testing · Lesson 6 of 6 · Previous: testable_code.py · Next module: 04_pydantic_models

    code:  src/lpe/modules/03_testing/src/tdd_and_coverage.py      (this file)
    tests: tests/modules/03_testing/test_tdd_and_coverage.py       (the lesson)

**TDD** flips the usual order: write a small failing test first, then just enough code to
pass it, then clean up. Repeat in tiny steps:

    RED       write ONE test for the next behaviour; run it; watch it fail
    GREEN     write the simplest code that passes (even if it looks silly)
    REFACTOR  remove duplication and tidy up, with the tests as a safety net

How this file was built (each step = one test in the test file, in the same order)
-------------------------------------------------------------------------------
1. RED ``1 -> "I"``.             GREEN ``return "I"``                (yes, really)
2. RED ``3 -> "III"``.           GREEN ``return "I" * number``
3. RED ``5 -> "V"``, ``10 -> "X"``.  GREEN an if-chain grows...
4. RED ``4 -> "IV"``, ``9 -> "IX"``. REFACTOR the if-chain into the ``_NUMERALS`` table
   plus a greedy loop. The tests stayed green the whole time.
5. RED ``1994 -> "MCMXCIV"``.    GREEN: already passes! Add the rest of the table rows.
6. RED ``0`` and ``4000`` raise ValueError. GREEN a range check.
7. RED ``from_roman``: ``"XIV" -> 14``. GREEN greedy parsing over the same table.
8. RED ``"IIII"`` is invalid.    GREEN round-trip check: ``to_roman(result) == numeral``.
9. Safety net: a round-trip test over all 3999 numbers.

**Coverage** then tells you which lines (and branches) no test executed. It finds
*untested* code; it can't tell you whether the tests check the right things.

What you will learn
-------------------
- The red/green/refactor loop, and "fake it till you make it".
- Letting tests drive the design: small steps, one behaviour at a time.
- Exhaustive checks when the input space is small (all 3999 numerals).
- Measuring coverage with ``pytest-cov``: ``term-missing`` reports and branch coverage.
- What a coverage number does and does not mean; why ``fail_under`` is in pyproject.

Key concepts
------------
TDD · red/green/refactor · round-trip testing · line vs branch coverage · coverage gates

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5.
- **pytest-cov** and **coverage** (both in the dev extras). Check: ``python -m pytest --version``
  lists ``pytest-cov`` under plugins. If missing: ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/03_testing/src/tdd_and_coverage.py

How to test (and measure coverage)
----------------------------------
::

    python -m pytest tests/modules/03_testing/test_tdd_and_coverage.py -v

    # coverage for the whole module, with the line numbers nobody tested:
    python -m pytest tests/modules/03_testing \\
        --cov=src/lpe/modules/03_testing/src --cov-branch --cov-report=term-missing

    # a browsable HTML report in htmlcov/index.html:
    python -m pytest tests/modules/03_testing \\
        --cov=src/lpe/modules/03_testing/src --cov-report=html

Try it yourself
---------------
1. Do the kata yourself in a new file ``my_roman.py``: start from empty functions and
   re-grow them, writing (or un-skipping with ``@pytest.mark.skip``) one test at a time.
2. Add lowercase support (``"xiv" -> 14``). Write the failing test first!
3. Run the module coverage command. A few lines are left untested on purpose (e.g.
   borrowing an unknown ISBN in lesson 2, a negative total in ``split_bill``). Write
   tests until only the ``main()`` calls under ``if __name__ == "__main__":`` are missing.
4. Write a test that gets 100% coverage of ``to_roman`` but would still pass with a
   wrong table entry. What does that tell you about coverage numbers?

Further reading
---------------
- Kent Beck, *Test-Driven Development: By Example* (2002)
- Martin Fowler, "Test Driven Development": https://martinfowler.com/bliki/TestDrivenDevelopment.html
- pytest-cov docs:          https://pytest-cov.readthedocs.io/
- coverage.py docs:         https://coverage.readthedocs.io/
- Branch coverage explained: https://coverage.readthedocs.io/en/latest/branch.html
- Roman numerals kata:       https://codingdojo.org/kata/RomanNumerals/
"""

from __future__ import annotations

_NUMERALS: tuple[tuple[int, str], ...] = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)
MIN_VALUE, MAX_VALUE = 1, 3999


def to_roman(number: int) -> str:
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError(f"expected an int, got {type(number).__name__}")
    if not MIN_VALUE <= number <= MAX_VALUE:
        raise ValueError(f"number must be between {MIN_VALUE} and {MAX_VALUE}, got {number}")
    parts = []
    for value, symbol in _NUMERALS:
        count, number = divmod(number, value)
        parts.append(symbol * count)
    return "".join(parts)


def from_roman(numeral: str) -> int:
    if not numeral:
        raise ValueError("empty numeral")
    total, position = 0, 0
    for value, symbol in _NUMERALS:
        while numeral.startswith(symbol, position):
            total += value
            position += len(symbol)
    # Reject leftovers ("XZ") and non-canonical forms ("IIII", "VX") by round-tripping.
    if position != len(numeral) or not MIN_VALUE <= total <= MAX_VALUE:
        raise ValueError(f"invalid roman numeral: {numeral!r}")
    if to_roman(total) != numeral:
        raise ValueError(f"invalid roman numeral: {numeral!r} (did you mean {to_roman(total)}?)")
    return total


def main() -> None:
    for n in (1, 4, 9, 14, 40, 1994, 2026, 3999):
        print(f"{n:>4} -> {to_roman(n)}")
    print("from_roman('MCMXCIV') ->", from_roman("MCMXCIV"))
    try:
        from_roman("IIII")
    except ValueError as err:
        print("from_roman('IIII') ->", err)


if __name__ == "__main__":
    main()
