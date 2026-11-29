"""
Lesson 8 — Dataclasses and Enums
================================

Module 01_oop_foundations · Lesson 8 of 8 · Previous: special_methods.py · Next module: 02_solid

What you will learn
-------------------
- ``@dataclass`` writes ``__init__``, ``__repr__``, and ``__eq__`` for you from type hints.
- ``field(default_factory=list)``: the dataclass fix for the mutable-default pitfall.
- ``__post_init__`` for validation after the generated ``__init__`` runs.
- ``frozen=True`` for immutable, hashable value objects; ``dataclasses.replace`` to make
  modified copies.
- ``order=True`` to compare and sort by fields; ``slots=True`` for lighter objects.
- ``Enum``: a fixed set of named values instead of "magic strings" like ``"pending"``.

Key concepts
------------
boilerplate reduction · immutability · validation · value objects · enumerations

Note: the file is named ``dataclasses_and_enums`` (not ``dataclasses``) so it doesn't
shadow the standard-library ``dataclasses`` module.

Prerequisites
-------------
- Python 3.11 or newer (``slots=True`` needs 3.10+, ``StrEnum`` needs 3.11+). Lessons 1–7.
- Nothing to install: standard library only (``dataclasses``, ``enum``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/dataclasses_and_enums.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k dataclasses

Try it yourself
---------------
1. Add a ``CANCELLED`` status that can only be reached from ``PENDING``.
2. Add a ``discount_percent: float = 0`` field to ``Order`` and use it in ``total``.
3. Rewrite ``BankAccount`` from lesson 1 as a dataclass. What did you have to keep by hand?

Further reading
---------------
- dataclasses: https://docs.python.org/3/library/dataclasses.html
- enum:        https://docs.python.org/3/library/enum.html
- Enum HOWTO:  https://docs.python.org/3/howto/enum.html
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum, StrEnum, auto


class OrderStatus(StrEnum):
    """StrEnum members are also strings, so they serialize nicely to JSON."""

    PENDING = auto()  # value "pending"
    PAID = auto()
    SHIPPED = auto()
    DELIVERED = auto()


ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING: {OrderStatus.PAID},
    OrderStatus.PAID: {OrderStatus.SHIPPED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
}


class Priority(Enum):
    LOW = 1
    NORMAL = 2
    HIGH = 3


@dataclass(frozen=True, order=True, slots=True)
class Point:
    """Frozen: immutable and hashable. order=True compares (x, y) like a tuple."""

    x: float
    y: float

    def distance_to(self, other: Point) -> float:
        return float(((self.x - other.x) ** 2 + (self.y - other.y) ** 2) ** 0.5)


@dataclass(frozen=True, slots=True)
class LineItem:
    sku: str
    unit_price: float
    quantity: int = 1

    def __post_init__(self) -> None:
        if self.quantity < 1:
            raise ValueError("quantity must be at least 1")
        if self.unit_price < 0:
            raise ValueError("unit_price cannot be negative")

    @property
    def subtotal(self) -> float:
        return round(self.unit_price * self.quantity, 2)


@dataclass
class Order:
    """A mutable dataclass with a list field and an Enum-based state machine."""

    order_id: str
    items: list[LineItem] = field(default_factory=list)  # NOT `= []`
    status: OrderStatus = OrderStatus.PENDING
    priority: Priority = Priority.NORMAL

    def add_item(self, item: LineItem) -> None:
        if self.status is not OrderStatus.PENDING:
            raise ValueError(f"cannot add items to a {self.status} order")
        self.items.append(item)

    @property
    def total(self) -> float:
        return round(sum(item.subtotal for item in self.items), 2)

    def advance_to(self, new_status: OrderStatus) -> None:
        if new_status not in ALLOWED_TRANSITIONS[self.status]:
            raise ValueError(f"cannot go from {self.status} to {new_status}")
        self.status = new_status


def main() -> None:
    a, b = Point(0, 0), Point(3, 4)
    print(a, "->", b, "distance:", a.distance_to(b))
    print("sorted points:", sorted([Point(2, 1), Point(1, 5), Point(1, 2)]))
    moved = replace(a, x=10)  # frozen objects are copied, never modified
    print("replace():", moved, "| original unchanged:", a)

    order = Order("A-100", priority=Priority.HIGH)
    order.add_item(LineItem("BOOK", 12.50, quantity=2))
    order.add_item(LineItem("PEN", 1.99))
    print(order)
    print("total:", order.total)

    for step in (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.PENDING):
        try:
            order.advance_to(step)
            print("status ->", order.status)
        except ValueError as err:
            print("rejected:", err)

    print("enum from value:", OrderStatus("paid"), "|", Priority(3).name)
    print("all statuses:", [s.value for s in OrderStatus])


if __name__ == "__main__":
    main()
