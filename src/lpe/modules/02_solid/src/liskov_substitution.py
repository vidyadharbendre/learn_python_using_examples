"""
Lesson 3 — L: Liskov Substitution Principle (LSP)
=================================================

Module 02_solid · Lesson 3 of 6 · Previous: open_closed.py · Next: interface_segregation.py

The principle
-------------
    "Objects of a subclass must be usable anywhere the parent class is expected,
    without breaking the program."  — paraphrasing Barbara Liskov (1987)

Passing the "is-a" test in English is not enough. A square *is a* rectangle in maths, but
a ``Square`` subclass that changes how ``set_width`` behaves breaks code written for
``Rectangle``. Inheritance must preserve **behaviour**, not just names.

What you will learn
-------------------
- Two famous violations: ``Square(Rectangle)`` and ``Penguin(Bird)`` that can't fly.
- The rules a subclass must follow:
    * accept at least what the parent accepts (don't strengthen preconditions);
    * deliver at least what the parent promises (don't weaken postconditions);
    * don't raise new kinds of exceptions the caller can't expect;
    * keep the parent's invariants.
- Fixes: separate abstractions, immutable value objects, and modelling *capabilities*
  (``FlyingBird``) instead of forcing everything into one hierarchy.
- How a single test written against the parent class catches LSP violations.

Key concepts
------------
behavioural subtyping · contracts · invariants · refused bequest

Prerequisites
-------------
- Python 3.11 or newer. 01_oop_foundations/inheritance.py.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/liskov_substitution.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k liskov

Try it yourself
---------------
1. Add an ``Ostrich``. Which base class should it extend?
2. Write ``ReadOnlyList(list)`` whose ``append`` raises. Which LSP rule does it break?
3. Write a test that runs ``width_change_behaves_correctly`` on every ``RectangleBad``
   subclass you can think of.

Further reading
---------------
- Liskov substitution principle: https://en.wikipedia.org/wiki/Liskov_substitution_principle
- Circle–ellipse problem (same issue): https://en.wikipedia.org/wiki/Circle%E2%80%93ellipse_problem
- Refused bequest smell: https://refactoring.guru/smells/refused-bequest
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol

# ======================================================================================
# BEFORE (1): Square breaks code that was written for Rectangle
# ======================================================================================


class RectangleBad:
    def __init__(self, width: float, height: float) -> None:
        self.width = width
        self.height = height

    def set_width(self, width: float) -> None:
        self.width = width  # promise: height stays the same

    def set_height(self, height: float) -> None:
        self.height = height

    def area(self) -> float:
        return self.width * self.height


class SquareBad(RectangleBad):
    def __init__(self, side: float) -> None:
        super().__init__(side, side)

    def set_width(self, width: float) -> None:
        self.width = width
        self.height = width  # silently breaks the parent's promise

    def set_height(self, height: float) -> None:
        self.width = height
        self.height = height


def width_change_behaves_correctly(rect: RectangleBad) -> bool:
    """Code written for RectangleBad, relying on its documented behaviour."""
    original_height = rect.height
    rect.set_width(10)
    return rect.area() == 10 * original_height


# ======================================================================================
# BEFORE (2): Penguin inherits a method it can't honour
# ======================================================================================


class BirdBad:
    def fly(self) -> str:
        return "flap flap"


class PenguinBad(BirdBad):
    def fly(self) -> str:
        raise NotImplementedError("penguins can't fly")  # surprise exception for callers


def make_birds_fly_bad(birds: list[BirdBad]) -> list[str]:
    return [bird.fly() for bird in birds]  # crashes as soon as a penguin shows up


# ======================================================================================
# AFTER (1): separate, immutable shapes behind a shared interface
# ======================================================================================


class Shape(Protocol):
    def area(self) -> float: ...


@dataclass(frozen=True)
class Rectangle:
    width: float
    height: float

    def area(self) -> float:
        return self.width * self.height

    def with_width(self, width: float) -> Rectangle:
        return Rectangle(width, self.height)


@dataclass(frozen=True)
class Square:
    side: float

    def area(self) -> float:
        return self.side**2

    def with_side(self, side: float) -> Square:
        return Square(side)


def total_area(shapes: list[Shape]) -> float:
    return sum(shape.area() for shape in shapes)


# ======================================================================================
# AFTER (2): model the capability, not a false promise
# ======================================================================================


class Bird(ABC):
    def __init__(self, name: str) -> None:
        self.name = name

    @abstractmethod
    def move(self) -> str:
        """Every bird can move: a promise ALL subclasses can keep."""


class FlyingBird(Bird):
    def move(self) -> str:
        return self.fly()

    def fly(self) -> str:
        return f"{self.name} flies"


class Sparrow(FlyingBird):
    pass


class Penguin(Bird):
    def move(self) -> str:
        return f"{self.name} swims"


def move_all(birds: list[Bird]) -> list[str]:
    return [bird.move() for bird in birds]  # safe for every Bird


def fly_all(birds: list[FlyingBird]) -> list[str]:
    return [bird.fly() for bird in birds]  # the type checker keeps penguins out


def main() -> None:
    print("BEFORE RectangleBad ok?", width_change_behaves_correctly(RectangleBad(2, 5)))
    print("BEFORE SquareBad    ok?", width_change_behaves_correctly(SquareBad(5)), "<- LSP broken")
    try:
        make_birds_fly_bad([BirdBad(), PenguinBad()])
    except NotImplementedError as err:
        print("BEFORE birds crashed:", err)

    rect = Rectangle(2, 5)
    print("AFTER  rect.with_width(10):", rect.with_width(10), "| original:", rect)
    print("AFTER  total area:", total_area([Rectangle(2, 5), Square(3)]))
    print("AFTER  move_all:", move_all([Sparrow("Jack"), Penguin("Pingu")]))
    print("AFTER  fly_all :", fly_all([Sparrow("Jack")]))


if __name__ == "__main__":
    main()
