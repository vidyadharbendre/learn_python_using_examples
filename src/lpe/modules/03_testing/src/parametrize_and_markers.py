"""
Lesson 3 — Parametrize and Markers: Many Cases, One Test
========================================================

Module 03_testing · Lesson 3 of 6 · Previous: fixtures_and_setup.py · Next: mocks_and_doubles.py

    code:  src/lpe/modules/03_testing/src/parametrize_and_markers.py   (this file)
    tests: tests/modules/03_testing/test_parametrize_and_markers.py    (the lesson)

When the same behaviour must hold for many inputs, writing ten near-identical tests is
noise. ``@pytest.mark.parametrize`` turns one test function into a *table* of cases, and
pytest reports each row separately. **Markers** label tests so you can skip them, expect
them to fail, or select groups of them from the command line.

What you will learn
-------------------
- ``@pytest.mark.parametrize`` with one and several arguments, and readable ``ids``.
- **Boundary value analysis**: test right at, just below, and just above each limit.
- Stacking parametrize decorators to test every combination.
- ``pytest.param(..., marks=..., id=...)`` to mark a single case.
- ``xfail(strict=True)`` to document a *known* limitation that must not silently change.
- ``skipif`` and ``pytest.importorskip`` for tests that need an optional tool.
- Custom markers (``slow``), registered in ``pyproject.toml``, selected with ``-m``.

Key concepts
------------
table-driven tests · boundary values · equivalence classes · markers · xfail · skip

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2.
- pytest (dev extras). The custom ``slow`` marker is registered under
  ``[tool.pytest.ini_options] markers`` in ``pyproject.toml``; ``--strict-markers`` (already
  on) turns a typo like ``@pytest.mark.slwo`` into an error.
- **Optional:** ``pip install hypothesis`` to un-skip the property-based test.

How to run
----------
::

    python src/lpe/modules/03_testing/src/parametrize_and_markers.py

How to test
-----------
::

    python -m pytest tests/modules/03_testing/test_parametrize_and_markers.py -v
    python -m pytest tests/modules/03_testing/test_parametrize_and_markers.py -v -rxs
    python -m pytest tests/modules/03_testing -m "not slow"
    python -m pytest tests/modules/03_testing -m slow
    python -m pytest --markers               # list every registered marker

``-rxs`` prints a summary of why tests were xfailed (x) or skipped (s).

Try it yourself
---------------
1. Add the boundary cases for grade "D" (59.99, 60, 60.01) to the grade table.
2. Fix the leetspeak limitation in ``password_problems``. What happens to the strict
   ``xfail`` test? Why is that a *good* thing?
3. Install hypothesis and run the property test. Then break ``is_leap_year`` and see the
   smallest failing example hypothesis finds.

Further reading
---------------
- Parametrizing tests:     https://docs.pytest.org/en/stable/how-to/parametrize.html
- Skip and xfail:          https://docs.pytest.org/en/stable/how-to/skipping.html
- Working with markers:    https://docs.pytest.org/en/stable/how-to/mark.html
- Boundary value analysis: https://en.wikipedia.org/wiki/Boundary-value_analysis
- Hypothesis (property-based testing): https://hypothesis.readthedocs.io/
"""

from __future__ import annotations

COMMON_PASSWORDS = frozenset({"password", "password1", "qwerty123", "letmein1", "iloveyou1"})
GRADE_BANDS: tuple[tuple[float, str], ...] = ((90, "A"), (80, "B"), (70, "C"), (60, "D"))


def password_problems(password: str) -> list[str]:
    """Return every rule the password breaks (an empty list means it is acceptable).

    Known limitation: leetspeak variants ("P@ssw0rd1") are not recognised as common.
    """
    problems = []
    if len(password) < 8:
        problems.append("too short")
    if not any(c.isdigit() for c in password):
        problems.append("needs a digit")
    if not any(c.isupper() for c in password):
        problems.append("needs an uppercase letter")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("too common")
    return problems


def is_strong(password: str) -> bool:
    return not password_problems(password)


def letter_grade(score: float) -> str:
    if not 0 <= score <= 100:
        raise ValueError(f"score must be between 0 and 100, got {score}")
    for minimum, grade in GRADE_BANDS:
        if score >= minimum:
            return grade
    return "F"


def is_leap_year(year: int) -> bool:
    """Gregorian rule: every 4 years, except centuries, except every 400 years."""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def main() -> None:
    for pw in ("abc", "Password1", "Tr0ub4dor&3"):
        print(f"{pw!r:15} problems: {password_problems(pw)}")
    print("grades:", [letter_grade(s) for s in (95, 89.99, 70, 59.9)])
    print("leap years:", [y for y in (1900, 2000, 2023, 2024) if is_leap_year(y)])


if __name__ == "__main__":
    main()
