"""
Lesson 2 — Encapsulation and Properties
=======================================

Module 01_oop_foundations · Lesson 2 of 8 · Previous: classes_and_objects.py · Next: class_and_static_methods.py

What you will learn
-------------------
- **Encapsulation**: an object protects its own data so it can never be put in an invalid
  state from outside.
- Python has no ``private`` keyword. By convention ``_name`` means "internal: don't touch".
- ``@property`` turns a method into an attribute you *read* like ``temp.celsius``.
- A property **setter** runs validation every time someone assigns a value.
- **Read-only** and **computed** properties (no setter; value derived from other data).
- ``__name`` (double underscore) triggers *name mangling*, mainly to avoid clashes in
  subclasses. It is not real security.

Key concepts
------------
invariants · ``_internal`` convention · ``@property`` · setters · computed attributes

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1 (classes_and_objects.py).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/01_oop_foundations/src/encapsulation.py

How to test
-----------
::

    python -m pytest tests/modules/test_01_oop_foundations.py -k encapsulation

Try it yourself
---------------
1. Add a ``kelvin`` property with a setter to ``Temperature``.
2. Give ``User`` an ``email`` property that rejects values without ``"@"``.
3. Try ``user.__password_hash`` and then ``user._User__password_hash``. What does this
   tell you about how "private" Python attributes are?

Further reading
---------------
- property():            https://docs.python.org/3/library/functions.html#property
- Private variables:     https://docs.python.org/3/tutorial/classes.html#private-variables
- Descriptor HOWTO (how properties work): https://docs.python.org/3/howto/descriptor.html
"""

from __future__ import annotations

import hashlib

ABSOLUTE_ZERO_C = -273.15


class Temperature:
    """Stores Celsius internally; exposes Celsius and Fahrenheit as validated properties."""

    def __init__(self, celsius: float) -> None:
        self.celsius = celsius  # goes through the setter below, so it is validated too

    @property
    def celsius(self) -> float:
        return self._celsius

    @celsius.setter
    def celsius(self, value: float) -> None:
        if value < ABSOLUTE_ZERO_C:
            raise ValueError(f"{value}°C is below absolute zero")
        self._celsius = value

    @property
    def fahrenheit(self) -> float:
        """Computed from the single source of truth (``_celsius``); never stored twice."""
        return self._celsius * 9 / 5 + 32

    @fahrenheit.setter
    def fahrenheit(self, value: float) -> None:
        self.celsius = (value - 32) * 5 / 9

    def __repr__(self) -> str:
        return f"Temperature(celsius={self._celsius!r})"


class User:
    """Shows read-only properties and a password that is never stored in plain text."""

    def __init__(self, username: str, password: str) -> None:
        if not username.isidentifier():
            raise ValueError("username must be letters, digits, or underscores")
        self._username = username
        self.__password_hash = self._hash(password)  # name-mangled to _User__password_hash

    @property
    def username(self) -> str:
        """Read-only: there is no setter, so ``user.username = "x"`` raises AttributeError."""
        return self._username

    def check_password(self, attempt: str) -> bool:
        return self._hash(attempt) == self.__password_hash

    def change_password(self, old: str, new: str) -> None:
        if not self.check_password(old):
            raise PermissionError("old password is incorrect")
        if len(new) < 8:
            raise ValueError("new password must be at least 8 characters")
        self.__password_hash = self._hash(new)

    @staticmethod
    def _hash(password: str) -> str:
        # Teaching example only. Real apps use a slow password hash (e.g. argon2, bcrypt).
        return hashlib.sha256(password.encode("utf-8")).hexdigest()


def main() -> None:
    t = Temperature(25)
    print(t, "->", f"{t.fahrenheit:.1f}°F")
    t.fahrenheit = 212
    print("after setting 212°F:", t)

    try:
        t.celsius = -300
    except ValueError as err:
        print("rejected:", err)

    user = User("ada", "correct horse")
    print("username:", user.username)
    print("password ok?", user.check_password("correct horse"))
    try:
        user.username = "grace"  # type: ignore[misc]  # read-only on purpose
    except AttributeError as err:
        print("read-only:", err)


if __name__ == "__main__":
    main()
