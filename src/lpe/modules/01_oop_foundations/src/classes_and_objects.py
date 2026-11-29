"""
Lesson 1 — Classes and Objects
==============================

Module 01_oop_foundations · Lesson 1 of 8 · Next: encapsulation.py

What you will learn
-------------------
- A **class** is a blueprint; an **object** (instance) is one thing built from it.
- ``__init__`` sets up a new object's starting state; ``self`` is that object.
- **Instance attributes** (each object has its own) vs **class attributes** (shared).
- **Methods**: functions defined in a class that act on ``self``.
- ``__repr__`` (for developers, unambiguous) vs ``__str__`` (for users, readable).
- Objects are mutable by default: methods can change their state.

Key concepts
------------
class · instance · ``self`` · state + behaviour · instance vs class attributes · repr/str

Prerequisites
-------------
- Python 3.11 or newer. Complete module 00_basics first (especially functions).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/classes_and_objects.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k classes

Try it yourself
---------------
1. Add a ``transfer_to(other: BankAccount, amount: float)`` method.
2. Add a class attribute ``bank_name = "PyBank"`` and print it from an instance.
3. Remove ``__repr__`` and print an account. What do you see instead?

Further reading
---------------
- Classes tutorial:        https://docs.python.org/3/tutorial/classes.html
- Class vs instance attrs: https://docs.python.org/3/tutorial/classes.html#class-and-instance-variables
- __repr__ / __str__:      https://docs.python.org/3/reference/datamodel.html#object.__repr__
"""

from __future__ import annotations


class InsufficientFundsError(Exception):
    """Raised when a withdrawal is larger than the balance."""


class BankAccount:
    """A bank account: state (owner, balance, history) plus behaviour (deposit, withdraw)."""

    # Class attribute: ONE value shared by every BankAccount.
    interest_rate: float = 0.02

    def __init__(self, owner: str, balance: float = 0.0) -> None:
        if balance < 0:
            raise ValueError("opening balance cannot be negative")
        # Instance attributes: each account gets its own copy.
        self.owner = owner
        self.balance = balance
        self.history: list[str] = []

    def deposit(self, amount: float) -> float:
        if amount <= 0:
            raise ValueError("deposit must be positive")
        self.balance += amount
        self.history.append(f"deposit {amount:.2f}")
        return self.balance

    def withdraw(self, amount: float) -> float:
        if amount <= 0:
            raise ValueError("withdrawal must be positive")
        if amount > self.balance:
            raise InsufficientFundsError(f"balance {self.balance:.2f} < {amount:.2f}")
        self.balance -= amount
        self.history.append(f"withdraw {amount:.2f}")
        return self.balance

    def projected_interest(self) -> float:
        """Read the class attribute through ``self``; Python looks it up on the class."""
        return round(self.balance * self.interest_rate, 2)

    def __repr__(self) -> str:
        """For developers: ideally looks like the code that recreates the object."""
        return f"BankAccount(owner={self.owner!r}, balance={self.balance!r})"

    def __str__(self) -> str:
        """For end users: what ``print()`` and f-strings show."""
        return f"{self.owner}'s account: {self.balance:,.2f}"


def main() -> None:
    alice = BankAccount("Alice", 100)
    bob = BankAccount("Bob")

    alice.deposit(50)
    alice.withdraw(30)
    bob.deposit(10)

    print(alice)  # __str__
    print(repr(bob))  # __repr__
    print("Alice history:", alice.history)
    print("Bob history:  ", bob.history, "(separate list per object)")

    print("interest:", alice.projected_interest())
    BankAccount.interest_rate = 0.05  # changing the CLASS attribute affects every instance
    print("interest after rate change:", alice.projected_interest())
    BankAccount.interest_rate = 0.02

    try:
        bob.withdraw(1_000)
    except InsufficientFundsError as err:
        print("refused:", err)


if __name__ == "__main__":
    main()
