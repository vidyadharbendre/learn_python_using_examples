"""
Lesson 7 — Error Handling with Exceptions
=========================================

Module 00_basics · Lesson 7 of 8 · Previous: comprehensions_and_generators.py · Next: files_and_paths.py

What you will learn
-------------------
- ``try / except / else / finally`` — and the exact order they run in.
- Catching *specific* exceptions (never a bare ``except:``).
- Defining a custom exception hierarchy so callers can catch broadly or precisely.
- Exception chaining with ``raise NewError(...) from err`` to keep the root cause.
- "Fail fast": validate inputs and raise clear errors instead of returning ``-1``.

Key concepts
------------
EAFP ("easier to ask forgiveness than permission") · exception hierarchy · chaining · cleanup

Prerequisites
-------------
- Python 3.11 or newer.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/error_handling.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k error_handling

Try it yourself
---------------
1. Add ``InvalidEmailError(ValidationError)`` and ``validate_email(text)``.
2. Remove ``from err`` in ``load_port`` and compare the tracebacks.
3. In ``safe_divide``, what happens if you ``return`` inside ``try``? Does ``finally`` run?

Further reading
---------------
- Errors and exceptions:  https://docs.python.org/3/tutorial/errors.html
- Built-in exceptions:    https://docs.python.org/3/library/exceptions.html
"""

from __future__ import annotations


class ValidationError(ValueError):
    """Custom exceptions subclass a built-in so callers can catch broadly or precisely."""


class InvalidAgeError(ValidationError):
    def __init__(self, age: int) -> None:
        super().__init__(f"age must be between 0 and 150, got {age}")
        self.age = age


def validate_age(age: int) -> int:
    """Raise early with a specific, descriptive error instead of returning a sentinel."""
    if not 0 <= age <= 150:
        raise InvalidAgeError(age)
    return age


def parse_int(text: str, default: int | None = None) -> int | None:
    """Catch only the exception you expect. Never use a bare ``except:``."""
    try:
        return int(text)
    except ValueError:
        return default


def safe_divide(a: float, b: float) -> tuple[float | None, list[str]]:
    """Show the order in which try / except / else / finally blocks run."""
    log: list[str] = []
    result: float | None = None
    try:
        log.append("try")
        result = a / b
    except ZeroDivisionError:
        log.append("except")
    else:
        log.append("else")  # runs only when no exception was raised
    finally:
        log.append("finally")  # ALWAYS runs: use it for cleanup
    return result, log


class ConfigError(Exception):
    """Raised when configuration cannot be loaded."""


def load_port(raw: str) -> int:
    """``raise ... from err`` keeps the original cause visible in the traceback."""
    try:
        port = int(raw)
    except ValueError as err:
        raise ConfigError(f"invalid port: {raw!r}") from err
    if not 1 <= port <= 65535:
        raise ConfigError(f"port out of range: {port}")
    return port


def main() -> None:
    print("parse_int('42'):", parse_int("42"))
    print("parse_int('x', 0):", parse_int("x", default=0))
    print("safe_divide(10, 2):", safe_divide(10, 2))
    print("safe_divide(1, 0):", safe_divide(1, 0))

    try:
        validate_age(200)
    except ValidationError as err:  # catches InvalidAgeError via its parent class
        print(f"{type(err).__name__}: {err}")

    try:
        load_port("eighty")
    except ConfigError as err:
        print(f"ConfigError: {err} (caused by {type(err.__cause__).__name__})")


if __name__ == "__main__":
    main()
