"""
Lesson 2 — Behavioural Patterns I: Strategy and Command
=======================================================

Module 05_design_patterns · Lesson 2 of 6 · Previous: creational_patterns.py · Next: observer_and_events.py

Both patterns turn **behaviour into a value** you can pass around, store, and swap.

- **Strategy**: "how should this be calculated?" is a parameter. Checkout doesn't know
  whether shipping is standard, express, or a flat promotional rate; it calls whatever
  strategy it was given. You met this in 02_solid/open_closed.py; here you see that in
  Python **a strategy is usually just a function**.
- **Command**: "do this action" becomes an object that remembers enough to **undo**
  itself. A list of commands gives you undo/redo, history, macros, and replay.

What you will learn
-------------------
- Strategy as ``Callable[[Parcel], Decimal]``: plain functions, lambdas, and objects with
  ``__call__`` all fit the same type, so mypy checks them all.
- When a strategy should be a class (it needs configuration, like ``FlatRate(amount)``).
- Choosing a strategy at runtime (``cheapest``) and spotting strategies in the standard
  library (``sorted(key=...)``, ``max(key=...)``).
- Command objects with ``execute``/``undo``, an ``Editor`` with undo and redo stacks, and
  why running a new command clears the redo stack.

Key concepts
------------
strategy · first-class functions · callable objects · command · undo/redo · history

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 01_oop_foundations/special_methods.py (``__call__``).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/strategy_and_command.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k strategy_and_command

Try it yourself
---------------
1. Add a ``free_over(threshold, fallback)`` function that *returns* a strategy (a closure):
   free shipping when ``parcel.order_total >= threshold``, otherwise ``fallback(parcel)``.
2. Add a ``Replace(start, end, text)`` command. Can you build it from ``Delete`` and
   ``Insert`` instead (a *macro* command)?
3. Limit the undo history to the last 50 commands (hint: ``collections.deque(maxlen=50)``).

Further reading
---------------
- Strategy:  https://refactoring.guru/design-patterns/strategy
- Command:   https://refactoring.guru/design-patterns/command
- Peter Norvig, design patterns in dynamic languages: https://norvig.com/design-patterns/
- Sorting with key functions: https://docs.python.org/3/howto/sorting.html#key-functions
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

CENT = Decimal("0.01")

# ======================================================================================
# STRATEGY: interchangeable shipping-cost algorithms
# ======================================================================================


@dataclass(frozen=True)
class Parcel:
    weight_kg: Decimal
    distance_km: int
    order_total: Decimal = Decimal("0")


# The whole "interface": anything you can call with a Parcel that returns a Decimal.
ShippingStrategy = Callable[[Parcel], Decimal]


def standard_shipping(parcel: Parcel) -> Decimal:
    return Decimal("4.99") + parcel.weight_kg * Decimal("0.50")


def express_shipping(parcel: Parcel) -> Decimal:
    return Decimal("9.99") + parcel.weight_kg * Decimal("1.20") + parcel.distance_km * CENT


@dataclass(frozen=True)
class FlatRate:
    """A strategy that needs configuration: a class with ``__call__`` fits the same type."""

    amount: Decimal

    def __call__(self, parcel: Parcel) -> Decimal:
        return self.amount


@dataclass
class Checkout:
    shipping: ShippingStrategy  # injected; Checkout never changes when strategies are added

    def quote(self, parcel: Parcel) -> Decimal:
        return self.shipping(parcel).quantize(CENT)


def cheapest(parcel: Parcel, options: dict[str, ShippingStrategy]) -> tuple[str, Decimal]:
    """Pick a strategy at runtime. ``min(key=...)`` is itself the strategy pattern."""
    name = min(options, key=lambda n: options[n](parcel))
    return name, options[name](parcel).quantize(CENT)


# ======================================================================================
# COMMAND: actions as objects that can be undone
# ======================================================================================


@dataclass
class Document:
    text: str = ""


class Command(Protocol):
    def execute(self, doc: Document) -> None: ...
    def undo(self, doc: Document) -> None: ...


@dataclass
class Insert:
    position: int
    content: str

    def execute(self, doc: Document) -> None:
        doc.text = doc.text[: self.position] + self.content + doc.text[self.position :]

    def undo(self, doc: Document) -> None:
        end = self.position + len(self.content)
        doc.text = doc.text[: self.position] + doc.text[end:]


@dataclass
class Delete:
    start: int
    end: int
    # Remembered during execute() so undo() can put it back. init=False: not a parameter.
    _removed: str = field(default="", init=False, repr=False)

    def execute(self, doc: Document) -> None:
        self._removed = doc.text[self.start : self.end]
        doc.text = doc.text[: self.start] + doc.text[self.end :]

    def undo(self, doc: Document) -> None:
        doc.text = doc.text[: self.start] + self._removed + doc.text[self.start :]


@dataclass
class Uppercase:
    _previous: str = field(default="", init=False, repr=False)

    def execute(self, doc: Document) -> None:
        self._previous = doc.text
        doc.text = doc.text.upper()

    def undo(self, doc: Document) -> None:
        doc.text = self._previous


class Editor:
    """The invoker: runs commands and keeps the undo/redo stacks."""

    def __init__(self, text: str = "") -> None:
        self.document = Document(text)
        self._undo_stack: list[Command] = []
        self._redo_stack: list[Command] = []

    def run(self, command: Command) -> None:
        command.execute(self.document)
        self._undo_stack.append(command)
        self._redo_stack.clear()  # a new action makes the old "future" invalid

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        command = self._undo_stack.pop()
        command.undo(self.document)
        self._redo_stack.append(command)
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        command = self._redo_stack.pop()
        command.execute(self.document)
        self._undo_stack.append(command)
        return True

    @property
    def text(self) -> str:
        return self.document.text

    def history(self) -> list[str]:
        return [repr(command) for command in self._undo_stack]


def main() -> None:
    print("— Strategy —")
    parcel = Parcel(weight_kg=Decimal("2.0"), distance_km=300, order_total=Decimal("80"))
    for strategy in (standard_shipping, express_shipping, FlatRate(Decimal("3.00"))):
        print(
            f"{getattr(strategy, '__name__', repr(strategy)):35} {Checkout(strategy).quote(parcel)}"
        )
    options: dict[str, ShippingStrategy] = {
        "standard": standard_shipping,
        "express": express_shipping,
        "promo": FlatRate(Decimal("5.49")),
        "pickup": lambda _parcel: Decimal("0"),
    }
    print("cheapest:", cheapest(parcel, options))

    print("\n— Command —")
    editor = Editor("hello world")
    editor.run(Insert(5, ","))
    editor.run(Delete(0, 1))
    editor.run(Insert(0, "H"))
    editor.run(Uppercase())
    print("after 4 commands:", repr(editor.text))
    print("history:", editor.history())
    editor.undo()
    editor.undo()
    print("after 2 undos:   ", repr(editor.text))
    editor.redo()
    print("after redo:      ", repr(editor.text))


if __name__ == "__main__":
    main()
