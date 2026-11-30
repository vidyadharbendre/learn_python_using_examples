"""
Lesson 4 — Adapters and the Composition Root: Plugging In the Outside World
===========================================================================

Module 12_clean_architecture · Lesson 4 of 6 · Previous: use_cases_and_ports.py · Next: enforcing_boundaries.py

Ports describe what the application needs; **adapters** provide it. ``library_app/``
has two kinds, both in ``library_app/adapters/``:

- **Driven** (secondary) adapters, which the application calls through its ports:
  ``memory.py`` and ``sqlite.py`` (storage), ``notifications.py`` (notifier, clock).
- **Driving** (primary) adapters, which call the application: ``cli.py`` turns
  ``library borrow m1 978...`` into ``library.borrow("m1", "978...")``. An HTTP API
  (module 08) would be another driving adapter calling the same use cases.

Finally, ``library_app/bootstrap.py`` is the **composition root**: the single place that
reads configuration and decides which adapter plugs into which port. Open these files
side by side with this lesson.

What you will learn
-------------------
- Implementing the same ports twice (in-memory and SQLite) and getting identical
  behaviour, which lesson 6's contract tests verify.
- **Mapping** between storage rows and domain objects inside the adapter
  (``_book_from_row``), so the domain never sees a database row.
- A **driving adapter** (the CLI) that only translates: arguments to use-case calls,
  results to text, and errors to **exit codes** (1 = refused by a rule, 2 = bad input).
- ``build(Config(...))``: switching storage, clock, and notifications by configuration,
  with no change to any use case.
- Persistence across runs: two separate "processes" sharing one SQLite file.

Key concepts
------------
adapter · driving (primary) vs driven (secondary) · mapping · composition root ·
configuration · dependency injection by hand (no framework) · exit codes

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 10_storage_caching (SQLite, unit of work).
  09_data_ingestion_pipeline lesson 6 (argparse CLIs).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/12_clean_architecture/src/adapters_and_composition.py

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k adapters_and_composition

Try it yourself
---------------
1. Write a ``JsonFileUnitOfWork`` adapter (all data in one JSON file, written atomically
   as in module 09). Add ``storage="json"`` to ``Config``. Which files did you change?
2. Write a tiny HTTP adapter with FastAPI (module 08): ``POST /loans`` calls
   ``library.borrow``. Map ``DomainError`` to 409 and ``NotFound`` to 404. How much logic
   did you have to copy from ``cli.py``? (Ideally: only the error mapping.)
3. Add ``--today 2026-12-25`` to the CLI so you can try overdue scenarios. Should that
   option live in the CLI adapter or in ``Config``?

Further reading
---------------
- Mark Seemann, "Composition Root": https://blog.ploeh.dk/2011/07/28/CompositionRoot/
- Percival & Gregory, ch. 13 "Dependency Injection (and Bootstrapping)":
  https://www.cosmicpython.com/book/chapter_13_dependency_injection.html
- Alistair Cockburn, "Hexagonal architecture": https://alistair.cockburn.us/hexagonal-architecture/
"""

from __future__ import annotations

import io
import sqlite3
import tempfile
from datetime import date
from pathlib import Path
from typing import Literal

from library_app.adapters import cli
from library_app.adapters.notifications import RecordingNotifier
from library_app.bootstrap import Config, build

DUNE, EMMA = "9780441013593", "9780141439587"
TODAY = date(2026, 11, 1)


def scenario(storage: Literal["memory", "sqlite"]) -> list[str]:
    """The same steps against any storage adapter. Returns what happened."""
    app = build(Config(storage=storage, today=TODAY))
    lib = app.library
    lib.register_member("m1", "Ada")
    lib.add_book(DUNE, "Dune", copies=1)
    receipt = lib.borrow("m1", DUNE)
    summary = lib.summary("m1")
    notifier = app.notifier
    assert isinstance(notifier, RecordingNotifier)
    app.close()
    return [str(receipt.due_on), str(summary.can_borrow), notifier.sent[0][1]]


def run_cli(app_config: Config, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    app = build(app_config)
    try:
        code = cli.run(list(argv), app.library, out)
    finally:
        app.close()
    return code, out.getvalue().strip()


def main() -> None:
    print("— one scenario, two storage adapters —")
    memory, sqlite_result = scenario("memory"), scenario("sqlite")
    print("  memory:", memory)
    print("  sqlite:", sqlite_result)
    print("  identical:", memory == sqlite_result)

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "library.db"
        config = Config(storage="sqlite", db_path=db, today=TODAY)

        print("\n— the CLI (a driving adapter); each call is a separate 'process' —")
        for argv in (
            ["add-book", DUNE, "Dune", "--copies", "1"],
            ["add-book", EMMA, "Emma"],
            ["register", "m1", "Ada"],
            ["register", "m2", "Lin"],
            ["borrow", "m1", DUNE],
            ["borrow", "m2", DUNE],  # refused: the only copy is out
            ["borrow", "m9", DUNE],  # unknown member
            ["borrow", "m1", "978-0-00-000000-1"],  # an invalid ISBN: bad input, exit 2
            ["status", "m1"],
        ):
            code, output = run_cli(config, *argv)
            print(f"  $ library {' '.join(argv):42} -> exit {code}: {output.splitlines()[0]}")

        print("\n— what the SQLite adapter stored (mapping rows <-> domain objects) —")
        conn = sqlite3.connect(db)
        for table in ("books", "loans"):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()  # table names are fixed here
            print(f"  {table}: {rows}")
        conn.close()

    print("\n— switching notifications by configuration only —")
    out = io.StringIO()
    app = build(Config(today=TODAY, notifications="print", out=out))
    app.library.register_member("m1", "Ada")
    app.library.add_book(DUNE, "Dune")
    app.library.borrow("m1", DUNE)
    print("  printed:", out.getvalue().strip())


if __name__ == "__main__":
    main()
