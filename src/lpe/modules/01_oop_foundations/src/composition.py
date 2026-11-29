"""
Lesson 6 — Composition over Inheritance
=======================================

Module 01_oop_foundations · Lesson 6 of 8 · Previous: polymorphism.py · Next: special_methods.py

What you will learn
-------------------
- **Composition** ("has-a"): build objects out of other objects. A Car *has an* Engine.
- **Inheritance** ("is-a"): a SportsCar *is a* Car.
- Why production code usually prefers composition:
    * parts can be swapped at runtime (electric vs petrol engine);
    * each part is small and testable on its own;
    * no fragile, deep class hierarchies.
- **Delegation**: the outer object forwards work to its parts.
- **Dependency injection**: pass parts *in* through ``__init__`` instead of creating them
  inside, which makes testing with fakes trivial. (Module 02_solid builds on this.)

Key concepts
------------
has-a vs is-a · delegation · swappable parts · dependency injection

Prerequisites
-------------
- Python 3.11 or newer. Lessons 4–5 (inheritance, Protocol).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/composition.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k composition

Try it yourself
---------------
1. Add a ``HybridEngine`` and give a car one, without touching ``Car``.
2. Add a ``Radio`` part with ``play(station)`` and a ``Car.play_radio`` method.
3. Sketch the inheritance version: ``ElectricCar(Car)``, ``PetrolCar(Car)``,
   ``ElectricCarWithRadio``… Count the classes. That growth is why we compose.

Further reading
---------------
- Composition vs inheritance (Real Python):
  https://realpython.com/inheritance-composition-python/
- "Favor object composition over class inheritance": Design Patterns (Gang of Four), ch. 1
"""

from __future__ import annotations

from typing import Protocol


class Engine(Protocol):
    """Any engine must offer these. Concrete engines don't need to inherit this."""

    horsepower: int

    def start(self) -> str: ...


class PetrolEngine:
    def __init__(self, horsepower: int) -> None:
        self.horsepower = horsepower

    def start(self) -> str:
        return "vroom"


class ElectricEngine:
    def __init__(self, horsepower: int) -> None:
        self.horsepower = horsepower

    def start(self) -> str:
        return "hum"


class FuelTank:
    def __init__(self, capacity: float) -> None:
        self.capacity = capacity
        self.level = 0.0

    def fill(self, litres: float) -> float:
        self.level = min(self.capacity, self.level + litres)
        return self.level


class Car:
    """A Car HAS an engine (injected), and optionally a fuel tank."""

    def __init__(self, model: str, engine: Engine, tank: FuelTank | None = None) -> None:
        self.model = model
        self.engine = engine  # dependency injection: the caller chooses the part
        self.tank = tank

    def start(self) -> str:
        """Delegation: the car asks its engine to do the real work."""
        return f"{self.model}: {self.engine.start()}"

    def refuel(self, litres: float) -> float:
        if self.tank is None:
            raise RuntimeError(f"{self.model} has no fuel tank")
        return self.tank.fill(litres)

    def swap_engine(self, engine: Engine) -> None:
        """Composition allows changing behaviour at runtime. Inheritance can't do this."""
        self.engine = engine


class FakeEngine:
    """A test double. Because Car takes any Engine, tests need no real engine."""

    horsepower = 0

    def __init__(self) -> None:
        self.started = False

    def start(self) -> str:
        self.started = True
        return "fake"


def main() -> None:
    petrol_car = Car("Roadster", PetrolEngine(180), FuelTank(capacity=50))
    electric_car = Car("Volt", ElectricEngine(150))

    print(petrol_car.start())
    print(electric_car.start())
    print("refuelled to", petrol_car.refuel(60), "litres (capped at capacity)")

    petrol_car.swap_engine(ElectricEngine(300))
    print("after engine swap:", petrol_car.start(), f"({petrol_car.engine.horsepower} hp)")

    try:
        electric_car.refuel(10)
    except RuntimeError as err:
        print("error:", err)


if __name__ == "__main__":
    main()
