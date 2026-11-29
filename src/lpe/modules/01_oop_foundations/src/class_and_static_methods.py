"""
Lesson 3 — Instance, Class, and Static Methods
==============================================

Module 01_oop_foundations · Lesson 3 of 8 · Previous: encapsulation.py · Next: inheritance.py

What you will learn
-------------------
- The three kinds of methods and what they receive automatically:
    * instance method  → ``self`` (one object)
    * ``@classmethod``  → ``cls``  (the class itself)
    * ``@staticmethod`` → nothing  (a plain function that lives in the class namespace)
- **Alternative constructors** with ``@classmethod``: ``Date.from_iso("2026-01-31")``.
- Why ``cls(...)`` beats hard-coding the class name: subclasses get the right type.
- Class-level state, such as counting how many objects were created.
- ``typing.Self`` (Python 3.11+) for methods that return "an instance of this class".

Key concepts
------------
``self`` vs ``cls`` · factory methods · class-level state · ``typing.Self``

Prerequisites
-------------
- Python 3.11 or newer (``typing.Self`` is new in 3.11). Lessons 1–2.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/class_and_static_methods.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k class_and_static

Try it yourself
---------------
1. Add ``Pizza.from_menu(name)`` that looks up toppings in a class-level dict.
2. Add ``SimpleDate.today()`` using ``datetime.date.today()``.
3. Why is ``is_valid_date`` a ``@staticmethod`` and not a ``@classmethod``?

Further reading
---------------
- classmethod:  https://docs.python.org/3/library/functions.html#classmethod
- staticmethod: https://docs.python.org/3/library/functions.html#staticmethod
- typing.Self (PEP 673): https://peps.python.org/pep-0673/
"""

from __future__ import annotations

from typing import ClassVar, Self

DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class SimpleDate:
    """A tiny date class (real code: use ``datetime.date``) to show the three method kinds."""

    def __init__(self, year: int, month: int, day: int) -> None:
        if not self.is_valid_date(year, month, day):
            raise ValueError(f"invalid date: {year}-{month}-{day}")
        self.year = year
        self.month = month
        self.day = day

    # --- instance method: works on ONE object via self --------------------------------
    def isoformat(self) -> str:
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    # --- class method: an alternative constructor --------------------------------------
    @classmethod
    def from_iso(cls, text: str) -> Self:
        """Parse 'YYYY-MM-DD'. ``cls`` is SimpleDate, or a subclass if called on one."""
        try:
            year, month, day = (int(part) for part in text.split("-"))
        except ValueError as err:
            raise ValueError(f"expected YYYY-MM-DD, got {text!r}") from err
        return cls(year, month, day)

    # --- static method: needs neither self nor cls -------------------------------------
    @staticmethod
    def is_leap_year(year: int) -> bool:
        return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)

    @staticmethod
    def is_valid_date(year: int, month: int, day: int) -> bool:
        if not 1 <= month <= 12 or day < 1:
            return False
        if month == 2 and not SimpleDate.is_leap_year(year):
            return day <= 28
        return day <= DAYS_IN_MONTH[month - 1]

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.year}, {self.month}, {self.day})"


class Pizza:
    """Class-level state shared by all instances, managed through class methods."""

    created_count: ClassVar[int] = 0

    def __init__(self, toppings: list[str]) -> None:
        self.toppings = list(toppings)  # copy, so the caller's list can't change ours
        type(self).created_count += 1

    @classmethod
    def margherita(cls) -> Self:
        return cls(["tomato", "mozzarella", "basil"])

    @classmethod
    def reset_count(cls) -> None:
        cls.created_count = 0

    def __repr__(self) -> str:
        return f"Pizza({self.toppings!r})"


def main() -> None:
    d = SimpleDate.from_iso("2024-02-29")
    print(repr(d), "->", d.isoformat())
    print(
        "2023 leap?", SimpleDate.is_leap_year(2023), "| 2000 leap?", SimpleDate.is_leap_year(2000)
    )
    try:
        SimpleDate.from_iso("2023-02-29")
    except ValueError as err:
        print("rejected:", err)

    Pizza.reset_count()
    Pizza.margherita()
    Pizza(["mushroom"])
    print("pizzas created:", Pizza.created_count)


if __name__ == "__main__":
    main()
