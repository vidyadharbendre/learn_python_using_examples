"""
Lesson 6 — Clean Architecture in Practice: One Feature Through Every Layer
==========================================================================

Module 12_clean_architecture · Lesson 6 of 6 · Previous: enforcing_boundaries.py · The end of the course

The real test of an architecture is the *next* change. This lesson follows one feature,
**renewing a loan**, through every layer of ``library_app/``, then runs the whole
application end to end, and finally checks the properties that make the design worth it.

How "renew a loan" was added, layer by layer
--------------------------------------------

=====================  ==================================================  ===================
Layer                  Change                                              Test without...
=====================  ==================================================  ===================
domain.py              ``Loan.renewed(today)``: not overdue, at most       anything (pure)
                       ``MAX_RENEWALS``, due date moves by ``LOAN_PERIOD``
                       + a ``RenewalNotAllowed`` error + a ``LoanRenewed``
                       event
application.py         ``Library.renew()``: load, ``loan.renewed()``,      database, CLI
                       save, commit, publish
adapters/sqlite.py     a ``renewals`` column (existing ``save`` already    the CLI
                       writes it)
adapters/memory.py     nothing                                             --
adapters/cli.py        a ``renew`` subcommand (shares ``borrow``'s code)   a database
bootstrap.py           nothing                                             --
=====================  ==================================================  ===================

Most of the *thinking* happened in the domain; the outer layers changed by a few lines.
That's the payoff: rules in one place, plumbing elsewhere.

What you will learn
-------------------
- Planning a feature from the inside out: rule, then use case, then adapters.
- Running the app for real: this file is also the program's entry point
  (``--db library.db borrow m1 978...``).
- **Contract testing the adapters at scale**: 300 random operations run against both
  the in-memory and SQLite storage must give identical results.
- Running the architecture check (lesson 5) as part of the test suite.
- When this structure is worth it, and when it's overkill.

Key concepts
------------
vertical slice · inside-out design · entry point · contract test · randomized testing ·
fitness function · YAGNI (you aren't gonna need it)

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5, and in a sense the whole course.
- Nothing to install: standard library only.

How to run
----------
::

    # the guided demo:
    python src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py

    # or use it as a real program, with a database file:
    python src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py --db /tmp/library.db add-book 9780441013593 Dune --copies 2
    python src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py --db /tmp/library.db register m1 Ada
    python src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py --db /tmp/library.db borrow m1 9780441013593
    python src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py --db /tmp/library.db status m1

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k clean_architecture_in_practice

Try it yourself
---------------
1. Add "a member may renew a loan only if nobody is waiting for that book" (you'll need
   the waiting list from lesson 3's exercise). List the files you change, inside out.
2. Add an HTTP API with FastAPI (module 08) as a second driving adapter. Run the same
   scenario through the CLI and the API, and compare the database afterwards.
3. Is this structure worth it for a 200-line script that runs once? For a service that
   ten people will change for five years? Where's the line, for you?

Further reading
---------------
- Robert C. Martin, *Clean Architecture* (2017)
- Percival & Gregory, *Architecture Patterns with Python* (free online): https://www.cosmicpython.com/
- Hynek Schlawack, "Design pressure" and testing at the boundaries: https://hynek.me/talks/design-pressure/
- Kent Beck, "Make the change easy, then make the easy change":
  https://x.com/KentBeck/status/250733358307500032
"""

from __future__ import annotations

import argparse
import io
import random
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from enforcing_boundaries import check
from library_app.adapters import cli
from library_app.adapters.notifications import FixedClock
from library_app.application import ApplicationError, Library
from library_app.bootstrap import Config, build
from library_app.domain import DomainError

START = date(2026, 11, 1)
CATALOGUE = {
    "9780441013593": "Dune",
    "9780141439587": "Emma",
    "9780807083697": "Kindred",
}
MEMBERS = ("m1", "m2", "m3")

# ======================================================================================
# 1. The renewal feature, end to end through the CLI, with time passing
# ======================================================================================


def cli_session(db: Path) -> list[tuple[str, int, str]]:
    """Each step runs as if it were a new process, on a given day. Returns the transcript."""
    steps: list[tuple[int, list[str]]] = [
        (0, ["add-book", "9780441013593", "Dune", "--copies", "1"]),
        (0, ["register", "m1", "Ada"]),
        (0, ["borrow", "m1", "9780441013593"]),
        (15, ["renew", "m1", "9780441013593"]),  # before the due date: ok
        (30, ["renew", "m1", "9780441013593"]),  # second renewal: ok
        (50, ["renew", "m1", "9780441013593"]),  # third: refused (and on time)
        (70, ["status", "m1"]),
        (70, ["renew", "m1", "9780441013593"]),  # now overdue: refused
        (70, ["return", "m1", "9780441013593"]),
    ]
    transcript = []
    for day, argv in steps:
        out = io.StringIO()
        app = build(Config(storage="sqlite", db_path=db, today=START + timedelta(days=day)))
        try:
            code = cli.run(argv, app.library, out)
        finally:
            app.close()
        transcript.append((f"day {day:2} $ library {' '.join(argv)}", code, out.getvalue().strip()))
    return transcript


# ======================================================================================
# 2. Contract test at scale: random operations, two storage adapters, same results
# ======================================================================================


def random_operations(seed: int, count: int) -> list[tuple[str, tuple[str, ...], int]]:
    """(operation, arguments, days to advance first)"""
    rng = random.Random(seed)
    operations: list[tuple[str, tuple[str, ...], int]] = []
    for _ in range(count):
        member, isbn = rng.choice(MEMBERS), rng.choice(list(CATALOGUE))
        operations.append(
            (
                rng.choice(["borrow", "borrow", "return_book", "renew", "summary"]),
                (member, isbn),
                rng.randint(0, 6),
            )
        )
    return operations


def replay(
    storage: Literal["memory", "sqlite"], operations: list[tuple[str, tuple[str, ...], int]]
) -> list[str]:
    app = build(Config(storage=storage, today=START))
    library: Library = app.library
    for isbn, title in CATALOGUE.items():
        library.add_book(isbn, title, copies=2)
    for member in MEMBERS:
        library.register_member(member, member.upper(), max_loans=2)
    outcomes = []
    for name, (member, isbn), advance in operations:
        assert isinstance(app.clock, FixedClock)  # Config(today=...) gives a FixedClock
        app.clock.current += timedelta(days=advance)
        try:
            result: Any = (
                library.summary(member)
                if name == "summary"
                else getattr(library, name)(member, isbn)
            )
            outcomes.append(f"{name}: {result}")
        except (DomainError, ApplicationError) as err:
            outcomes.append(f"{name}: REFUSED {type(err).__name__}")
    app.close()
    return outcomes


# ======================================================================================
# Entry point: a real program, or the guided demo
# ======================================================================================


def run_program(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--db", type=Path, required=True)
    known, rest = parser.parse_known_args(argv)
    app = build(Config(storage="sqlite", db_path=known.db, notifications="print", out=sys.stdout))
    try:
        return cli.run(rest, app.library, sys.stdout)
    finally:
        app.close()


def demo() -> None:
    print("— 1. the renewal feature, end to end (SQLite file, a new 'process' per step) —")
    with tempfile.TemporaryDirectory() as tmp:
        for prompt, code, output in cli_session(Path(tmp) / "library.db"):
            first, *more = output.splitlines() or [""]
            print(f"  {prompt:44} exit {code}: {first}")
            for line in more:
                print(f"  {'':52}{line}")

    print("\n— 2. contract test: 300 random operations on both storage adapters —")
    operations = random_operations(seed=2026, count=300)
    memory, sqlite = replay("memory", operations), replay("sqlite", operations)
    refused = sum("REFUSED" in line for line in memory)
    print(
        f"  identical results: {memory == sqlite} ({len(memory)} operations, {refused} refused by rules or not found)"
    )

    print("\n— 3. architecture check (lesson 5) —")
    violations = check()
    print(f"  dependency rule violations: {len(violations)}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        return run_program(argv)
    demo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
