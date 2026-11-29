"""
Lesson 5 — Polymorphism, Duck Typing, and Protocols
===================================================

Module 01_oop_foundations · Lesson 5 of 8 · Previous: inheritance.py · Next: composition.py

What you will learn
-------------------
- **Polymorphism** ("many forms"): one piece of code works with many types, as long as
  they all offer the same methods. The caller does not care *which* class it gets.
- Polymorphism through **inheritance**: children of a common ABC (``Shape``).
- **Duck typing**: "if it walks like a duck and quacks like a duck…" Python only checks
  that the method exists when called, not the class.
- ``typing.Protocol``: duck typing that the type checker (mypy) can verify. A class
  satisfies a Protocol just by having the right methods, with no inheritance needed.
- Replacing long ``if isinstance(...)`` chains with polymorphic method calls.

Key concepts
------------
shared interface · duck typing · structural typing (Protocol) · open for extension

Prerequisites
-------------
- Python 3.11 or newer. Lesson 4 (inheritance.py).
- Nothing to install: standard library only (``abc``, ``math``, ``typing``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/polymorphism.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k polymorphism

Try it yourself
---------------
1. Add a ``Triangle(Shape)``. Notice ``total_area`` needs no changes at all.
2. Add a ``SlackNotifier`` without inheriting anything; pass it to ``notify_all``.
3. Remove ``send`` from ``SmsNotifier`` and run ``mypy src``. What does mypy report?

Further reading
---------------
- Duck typing (glossary): https://docs.python.org/3/glossary.html#term-duck-typing
- Protocols (PEP 544):    https://peps.python.org/pep-0544/
- mypy protocols guide:   https://mypy.readthedocs.io/en/stable/protocols.html
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Protocol

# --- 1. Polymorphism through a shared base class -------------------------------------


class Shape(ABC):
    @abstractmethod
    def area(self) -> float: ...

    @abstractmethod
    def perimeter(self) -> float: ...

    def summary(self) -> str:
        return f"{type(self).__name__}: area={self.area():.2f}, perimeter={self.perimeter():.2f}"


class Rectangle(Shape):
    def __init__(self, width: float, height: float) -> None:
        self.width = width
        self.height = height

    def area(self) -> float:
        return self.width * self.height

    def perimeter(self) -> float:
        return 2 * (self.width + self.height)


class Circle(Shape):
    def __init__(self, radius: float) -> None:
        self.radius = radius

    def area(self) -> float:
        return math.pi * self.radius**2

    def perimeter(self) -> float:
        return 2 * math.pi * self.radius


def total_area(shapes: Iterable[Shape]) -> float:
    """Works for ANY Shape, including ones written next year. No isinstance checks."""
    return sum(shape.area() for shape in shapes)


# --- 2. Duck typing checked by mypy: Protocol ------------------------------------------


class Notifier(Protocol):
    """Anything with a ``send(message) -> str`` method is a Notifier. No base class needed."""

    def send(self, message: str) -> str: ...


class EmailNotifier:  # note: does NOT inherit from Notifier
    def __init__(self, address: str) -> None:
        self.address = address

    def send(self, message: str) -> str:
        return f"email to {self.address}: {message}"


class SmsNotifier:
    def __init__(self, phone: str) -> None:
        self.phone = phone

    def send(self, message: str) -> str:
        return f"sms to {self.phone}: {message}"


def notify_all(notifiers: Iterable[Notifier], message: str) -> list[str]:
    return [notifier.send(message) for notifier in notifiers]


# --- 3. Built-in polymorphism you already use ------------------------------------------


def describe_length(obj: object) -> str:
    """``len()`` works on str, list, dict… because each defines ``__len__``."""
    try:
        return f"{type(obj).__name__} of length {len(obj)}"  # type: ignore[arg-type]
    except TypeError:
        return f"{type(obj).__name__} has no length"


def main() -> None:
    shapes: list[Shape] = [Rectangle(3, 4), Circle(1)]
    for shape in shapes:
        print(shape.summary())  # same call, different behaviour per class
    print(f"total area: {total_area(shapes):.2f}")

    for line in notify_all([EmailNotifier("ada@example.com"), SmsNotifier("+1-555-0100")], "Hi"):
        print(line)

    for obj in ("hello", [1, 2, 3], {"a": 1}, 42):
        print(describe_length(obj))


if __name__ == "__main__":
    main()
