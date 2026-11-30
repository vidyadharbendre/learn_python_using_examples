"""
Lesson 3 — Schema Migrations: Changing a Live Database Safely
=============================================================

Module 10_storage_caching · Lesson 3 of 6 · Previous: repository_and_unit_of_work.py · Next: caching_basics.py

Your schema will change: a new column, a renamed table, a new index. On your laptop you
can delete the database and start again. In production, the database holds real
customers' data and must be **upgraded in place**, on every server, in the same order,
exactly once.

A **migration** is a small, numbered, permanent step: "version 3: add a ``phone``
column". The database remembers which version it is at, and on startup the app applies
any newer steps in order. Tools like Alembic (SQLAlchemy) and Django migrations do this
at scale. Here you build the core of one in about 60 lines, so the idea is clear.

What you will learn
-------------------
- ``PRAGMA user_version``: SQLite's built-in integer for "which schema version is this?".
- An ordered list of ``Migration(version, description, steps)``, applied one at a time,
  **each in its own transaction** together with the version bump, so a failure leaves the
  database at the last good version (SQLite can roll back ``ALTER TABLE``; MySQL can't).
- **Idempotent startup**: running ``migrate()`` again does nothing.
- **Data migrations**: backfilling a new column from existing data, in Python.
- The "expand, then contract" approach for renames: add the new column, copy, switch the
  code over, and only later remove the old column, so old and new code can run together.
- Refusing to run against a database that is **newer** than the code (a downgrade).
- Validating the migration list itself: versions must be 1, 2, 3, ... with no gaps.

Key concepts
------------
schema migration · schema version · forward-only migrations · transactional DDL ·
data migration · backfill · expand/contract · downgrade protection

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. SQL ``ALTER TABLE`` and ``CREATE INDEX``.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/schema_migrations.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k schema_migrations

Try it yourself
---------------
1. Add migration 5: a ``deleted_at`` column for "soft deletes", plus an index on it.
2. Make migration 4 fail halfway (raise inside ``backfill_display_name``) and check that
   the database is still at version 3 with its data intact.
3. Why should you never *edit* a migration that has already run in production? What
   would happen on a server that already applied the old version of it?

Further reading
---------------
- SQLite ALTER TABLE (and its limits): https://www.sqlite.org/lang_altertable.html
- PRAGMA user_version: https://www.sqlite.org/pragma.html#pragma_user_version
- Alembic tutorial (production migrations for SQLAlchemy): https://alembic.sqlalchemy.org/en/latest/tutorial.html
- Martin Fowler, "Evolutionary Database Design": https://martinfowler.com/articles/evodb.html
- "Expand and contract" (parallel change): https://martinfowler.com/bliki/ParallelChange.html
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass

Step = str | Callable[[sqlite3.Connection], None]  # SQL to run, or a Python function


@dataclass(frozen=True)
class Migration:
    version: int
    description: str
    steps: tuple[Step, ...]


class MigrationError(Exception):
    pass


# ======================================================================================
# The migration history of a small "customers" table.
# Rule: never edit or delete a migration once it has run anywhere. Only append new ones.
# ======================================================================================


def backfill_display_name(conn: sqlite3.Connection) -> None:
    """A data migration: compute the new column from existing data."""
    rows = conn.execute("SELECT id, first_name, last_name FROM customers").fetchall()
    conn.executemany(
        "UPDATE customers SET display_name = ? WHERE id = ?",
        [(f"{first} {last[:1]}." if last else first, row_id) for row_id, first, last in rows],
    )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        1,
        "create customers",
        (
            "CREATE TABLE customers (id INTEGER PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT NOT NULL DEFAULT '')",
        ),
    ),
    Migration(
        2,
        "add email",
        (
            "ALTER TABLE customers ADD COLUMN email TEXT",
            "CREATE UNIQUE INDEX idx_customers_email ON customers(email)",
        ),
    ),
    Migration(
        3,
        "add created_at",
        (
            "ALTER TABLE customers ADD COLUMN created_at TEXT NOT NULL DEFAULT '1970-01-01T00:00:00+00:00'",
        ),
    ),
    Migration(
        4,
        "add display_name (expand + backfill)",
        ("ALTER TABLE customers ADD COLUMN display_name TEXT", backfill_display_name),
    ),
)


# ======================================================================================
# The runner
# ======================================================================================


def current_version(conn: sqlite3.Connection) -> int:
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version


def check_history(migrations: Sequence[Migration]) -> None:
    versions = [m.version for m in migrations]
    if versions != list(range(1, len(migrations) + 1)):
        raise MigrationError(
            f"migration versions must be 1..{len(migrations)} in order, got {versions}"
        )


def migrate(
    conn: sqlite3.Connection,
    migrations: Sequence[Migration] = MIGRATIONS,
    target: int | None = None,
) -> list[int]:
    """Apply pending migrations (up to ``target``). Returns the versions applied.

    ``conn`` must be in autocommit mode (``isolation_level=None``) so we control transactions.
    """
    check_history(migrations)
    latest = len(migrations) if target is None else target
    version = current_version(conn)
    if version > len(migrations):
        raise MigrationError(
            f"database is at version {version}, but this code only knows up to {len(migrations)}: refusing to run (was it upgraded by newer code?)"
        )
    applied = []
    for migration in migrations[version:latest]:
        conn.execute("BEGIN")
        try:
            for step in migration.steps:
                if isinstance(step, str):
                    conn.execute(step)
                else:
                    step(conn)
            conn.execute(
                f"PRAGMA user_version = {migration.version}"
            )  # PRAGMA can't take ? parameters
            conn.execute("COMMIT")
        except Exception as err:
            conn.execute("ROLLBACK")  # SQLite rolls back schema changes too
            raise MigrationError(
                f"migration {migration.version} ({migration.description}) failed: {err}"
            ) from err
        applied.append(migration.version)
    return applied


def columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def connect(path: str = ":memory:") -> sqlite3.Connection:
    return sqlite3.connect(path, isolation_level=None)


def main() -> None:
    conn = connect()
    print("new database, version", current_version(conn))
    print("migrate to 2 ->", migrate(conn, target=2), "| columns:", columns(conn, "customers"))
    conn.executemany(
        "INSERT INTO customers (first_name, last_name, email) VALUES (?, ?, ?)",
        [("Ada", "Lovelace", "ada@example.com"), ("Lin", "", "lin@example.com")],
    )
    print("(existing data written at version 2)")
    print("migrate       ->", migrate(conn), "| version", current_version(conn))
    print("migrate again ->", migrate(conn), "(nothing to do)")
    print(
        "rows:",
        conn.execute(
            "SELECT first_name, email, created_at, display_name FROM customers"
        ).fetchall(),
    )

    print("\n— a failing migration rolls back completely —")
    broken = (
        *MIGRATIONS,
        Migration(
            5,
            "add tier",
            ("ALTER TABLE customers ADD COLUMN tier TEXT", "INSERT INTO nowhere VALUES (1)"),
        ),
    )
    try:
        migrate(conn, broken)
    except MigrationError as err:
        print("error:", err)
    print(
        "still at version",
        current_version(conn),
        "| 'tier' column exists?",
        "tier" in columns(conn, "customers"),
    )

    print("\n— protecting against mistakes —")
    for bad in ((MIGRATIONS[0], MIGRATIONS[2]), MIGRATIONS[:2]):
        try:
            migrate(conn, bad)
        except MigrationError as err:
            print("error:", err)
    conn.close()


if __name__ == "__main__":
    main()
