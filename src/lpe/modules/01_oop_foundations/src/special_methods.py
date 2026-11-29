"""
Lesson 7 — Special ("Dunder") Methods
=====================================

Module 01_oop_foundations · Lesson 7 of 8 · Previous: composition.py · Next: dataclasses_and_enums.py

What you will learn
-------------------
- Special methods (double-underscore, "dunder") let your objects work with Python's
  built-in syntax: ``==``, ``<``, ``+``, ``len()``, ``in``, ``for``, ``[]``, ``hash()``.
- ``__eq__`` and ``__hash__`` go together: equal objects must have equal hashes, or
  sets and dict keys break.
- ``functools.total_ordering``: define ``__eq__`` and ``__lt__``, get ``<= > >=`` free.
- Returning ``NotImplemented`` lets Python try the other operand (and gives a clean
  ``TypeError`` for unsupported types).
- Container protocol: ``__len__``, ``__iter__``, ``__contains__``, ``__getitem__``.

Key concepts
------------
data model · operator overloading · value objects · hash/eq contract · container protocol

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–6.
- Nothing to install: standard library only (``functools``, ``decimal``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/special_methods.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k special_methods

Try it yourself
---------------
1. Add ``__mul__`` so ``Money("10.00") * 3`` works.
2. Add ``__bool__`` to ``Money`` so zero money is falsy.
3. Delete ``__hash__`` from ``Money`` and try ``{Money("1.00")}``. Read the error.

Further reading
---------------
- Data model (special methods): https://docs.python.org/3/reference/datamodel.html#special-method-names
- functools.total_ordering:     https://docs.python.org/3/library/functools.html#functools.total_ordering
- decimal (exact money maths):  https://docs.python.org/3/library/decimal.html
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from functools import total_ordering


@total_ordering
class Money:
    """An immutable value object. Uses Decimal because floats can't represent cents exactly."""

    __slots__ = ("_amount", "_currency")

    def __init__(self, amount: str | int | Decimal, currency: str = "USD") -> None:
        self._amount = Decimal(amount).quantize(Decimal("0.01"))
        self._currency = currency.upper()

    @property
    def amount(self) -> Decimal:
        return self._amount

    @property
    def currency(self) -> str:
        return self._currency

    def _check_same_currency(self, other: Money) -> None:
        if self._currency != other._currency:
            raise ValueError(f"currency mismatch: {self._currency} vs {other._currency}")

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_same_currency(other)
        return Money(self._amount + other._amount, self._currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_same_currency(other)
        return Money(self._amount - other._amount, self._currency)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return (self._amount, self._currency) == (other._amount, other._currency)

    def __hash__(self) -> int:
        return hash((self._amount, self._currency))  # same fields as __eq__

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_same_currency(other)
        return self._amount < other._amount

    def __repr__(self) -> str:
        return f"Money('{self._amount}', '{self._currency}')"

    def __str__(self) -> str:
        return f"{self._amount:,} {self._currency}"


class Playlist:
    """A custom container: supports len(), in, for-loops, and indexing."""

    def __init__(self, name: str, songs: list[str] | None = None) -> None:
        self.name = name
        self._songs = list(songs or [])

    def add(self, song: str) -> None:
        self._songs.append(song)

    def __len__(self) -> int:
        return len(self._songs)

    def __iter__(self) -> Iterator[str]:
        return iter(self._songs)

    def __contains__(self, song: object) -> bool:
        return song in self._songs

    def __getitem__(self, index: int) -> str:
        return self._songs[index]

    def __repr__(self) -> str:
        return f"Playlist({self.name!r}, {len(self)} songs)"


def main() -> None:
    price = Money("19.99")
    tax = Money("1.60")
    print(price, "+", tax, "=", price + tax)
    print("equal?", Money("5") == Money("5.00"), "| less?", tax < price, "| >=?", price >= tax)
    print("sorted:", sorted([Money("3"), Money("1"), Money("2")]))
    print("as set (duplicates removed):", {Money("1"), Money("1.00"), Money("2")})
    print("float pitfall:", 0.1 + 0.2, "vs Decimal:", Money("0.10") + Money("0.20"))

    playlist = Playlist("Focus", ["Song A", "Song B"])
    playlist.add("Song C")
    print(playlist, "| first:", playlist[0], "| has 'Song B'?", "Song B" in playlist)
    for number, song in enumerate(playlist, start=1):
        print(f"  {number}. {song}")


if __name__ == "__main__":
    main()
