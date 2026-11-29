"""
Lesson 4 — Control Flow
=======================

Module 00_basics · Lesson 4 of 8 · Previous: data_structures.py · Next: functions.py

What you will learn
-------------------
- ``if / elif / else`` chains and why branch *order* matters.
- Chained comparisons: ``0 <= score <= 100``.
- ``for`` loops with ``range`` and ``enumerate``; ``while`` loops.
- Early ``return`` and the lesser-known ``for ... else``.
- Conditional expressions: ``a if cond else b``.
- Structural pattern matching with ``match / case`` (Python 3.10+).

Key concepts
------------
branching · iteration · loop termination · guard clauses · pattern matching

Prerequisites
-------------
- Python 3.11 or newer (``match`` requires 3.10+).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/control_flow.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k control_flow

Try it yourself
---------------
1. Add a ``case ["drop", item]:`` branch to ``describe_command``.
2. Rewrite ``letter_grade`` with a loop over ``[(90, "A"), (80, "B"), ...]``.
3. ``collatz_steps`` uses a ``while`` loop. Could it be an infinite loop? Why not here?

Further reading
---------------
- Control flow tutorial:   https://docs.python.org/3/tutorial/controlflow.html
- Pattern matching (PEP 636 tutorial): https://peps.python.org/pep-0636/
"""

from __future__ import annotations

from collections.abc import Iterable


def fizzbuzz(n: int) -> list[str]:
    """Classic loop + branching exercise for 1..n inclusive."""
    result: list[str] = []
    for i in range(1, n + 1):
        if i % 15 == 0:
            result.append("FizzBuzz")
        elif i % 3 == 0:
            result.append("Fizz")
        elif i % 5 == 0:
            result.append("Buzz")
        else:
            result.append(str(i))
    return result


def letter_grade(score: float) -> str:
    """Ordered elif chain: the first matching branch wins, so check high to low."""
    if not 0 <= score <= 100:  # chained comparison
        raise ValueError(f"score must be between 0 and 100, got {score}")
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def first_negative_index(numbers: Iterable[float]) -> int | None:
    """``enumerate`` gives (index, value) pairs; return early when found."""
    for index, value in enumerate(numbers):
        if value < 0:
            return index
    return None


def is_prime(n: int) -> bool:
    """for-else: the ``else`` runs only if the loop finished without ``break``."""
    if n < 2:
        return False
    for divisor in range(2, int(n**0.5) + 1):
        if n % divisor == 0:
            break
    else:
        return True
    return False


def collatz_steps(n: int) -> int:
    """``while`` loops run until a condition becomes false."""
    if n < 1:
        raise ValueError("n must be >= 1")
    steps = 0
    while n != 1:
        n = n // 2 if n % 2 == 0 else 3 * n + 1  # conditional expression
        steps += 1
    return steps


def describe_command(command: str) -> str:
    """Structural pattern matching (Python 3.10+) on a split command string."""
    match command.split():
        case ["go", direction]:
            return f"moving {direction}"
        case ["pick", "up", item]:
            return f"picked up {item}"
        case ["quit" | "exit"]:
            return "goodbye"
        case []:
            return "no command"
        case _:
            return f"unknown command: {command!r}"


def main() -> None:
    print("fizzbuzz(15):", fizzbuzz(15))
    print("grade(85):", letter_grade(85))
    print("first negative in [3, 1, -2, 5]:", first_negative_index([3, 1, -2, 5]))
    print("primes < 20:", [n for n in range(20) if is_prime(n)])
    print("collatz_steps(27):", collatz_steps(27))
    for cmd in ("go north", "pick up lamp", "exit", "", "dance"):
        print(f"{cmd!r:16} -> {describe_command(cmd)}")


if __name__ == "__main__":
    main()
