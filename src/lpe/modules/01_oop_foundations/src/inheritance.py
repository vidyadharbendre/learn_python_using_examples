"""
Lesson 4 — Inheritance
======================

Module 01_oop_foundations · Lesson 4 of 8 · Previous: class_and_static_methods.py · Next: polymorphism.py

What you will learn
-------------------
- **Inheritance** lets a class reuse and extend another class's attributes and methods.
    * **Parent class (base class)**: what is common to many classes — here ``Animal``.
    * **Child class (derived class)**: inherits everything, then adds or changes
      behaviour — here ``Dog`` and ``Cat``.
- **Overriding**: a child replaces a parent method with its own version.
- ``super()`` calls the parent's version, so you *extend* instead of copy-paste.
- **Abstract base classes** (``abc.ABC`` + ``@abstractmethod``): a parent that cannot be
  instantiated and *forces* children to implement certain methods.
- ``isinstance`` / ``issubclass`` and the "is-a" test: a Dog *is an* Animal.
- **Method Resolution Order (MRO)**: the order Python searches classes for a method.

Key concepts
------------
base/derived class · overriding · ``super()`` · abstract methods · is-a · MRO

When to use it: only for a true "is-a" relationship with shared behaviour. If you just
want to *reuse* code, prefer composition (lesson 6).

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3.
- Nothing to install: standard library only (``abc``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/inheritance.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k inheritance

Try it yourself
---------------
1. Add a ``Cow`` class. What happens if you forget to implement ``make_sound``?
2. Add ``GuideDog(Dog)`` whose ``describe()`` extends ``Dog``'s with ``super()``.
3. Print ``GuideDog.__mro__``. Read it left to right.

Further reading
---------------
- Inheritance tutorial: https://docs.python.org/3/tutorial/classes.html#inheritance
- abc module:           https://docs.python.org/3/library/abc.html
- super():              https://docs.python.org/3/library/functions.html#super
- MRO explained:        https://docs.python.org/3/howto/mro.html
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class Animal(ABC):
    """Parent (base) class. Abstract: you cannot create a plain ``Animal()``."""

    def __init__(self, name: str, species: str) -> None:
        self.name = name
        self.species = species

    @abstractmethod
    def make_sound(self) -> str:
        """Every concrete child MUST implement this, or it cannot be instantiated."""

    def describe(self) -> str:
        """Shared behaviour, inherited by every child unchanged unless overridden."""
        return f"{self.name} the {self.species} says {self.make_sound()}"


class Dog(Animal):
    """Child (derived) class: a Dog *is an* Animal."""

    def __init__(self, name: str, tricks: list[str] | None = None) -> None:
        super().__init__(name, species="Dog")  # let the parent set up shared state
        self.tricks = tricks or []  # then add Dog-specific state

    def make_sound(self) -> str:  # override the abstract method
        return "Woof!"

    def fetch(self) -> str:  # brand-new behaviour only Dogs have
        return f"{self.name} fetches the ball"


class Cat(Animal):
    def __init__(self, name: str) -> None:
        super().__init__(name, species="Cat")

    def make_sound(self) -> str:
        return "Meow!"

    def describe(self) -> str:
        """Override AND extend: reuse the parent's text via super(), then add to it."""
        return super().describe() + " (and ignores you)"


class Puppy(Dog):
    """Multi-level inheritance: Puppy → Dog → Animal."""

    def make_sound(self) -> str:
        return "Yip!"


def main() -> None:
    my_dog = Dog("Buddy", tricks=["sit", "roll over"])
    print(f"My {my_dog.species} named {my_dog.name} says: {my_dog.make_sound()}")

    for animal in (my_dog, Cat("Tom"), Puppy("Rex")):
        print(animal.describe())

    print("Buddy is an Animal?", isinstance(my_dog, Animal))
    print("Puppy subclass of Dog?", issubclass(Puppy, Dog))
    print("Puppy MRO:", [cls.__name__ for cls in Puppy.__mro__])

    try:
        Animal("Generic", "Unknown")  # type: ignore[abstract]  # fails on purpose
    except TypeError as err:
        print("cannot instantiate:", err)


if __name__ == "__main__":
    main()
