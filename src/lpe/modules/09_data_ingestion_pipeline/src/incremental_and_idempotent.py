"""
Lesson 4 — Loading Safely: Idempotent Upserts, Checkpoints, and Atomic Writes
=============================================================================

Module 09_data_ingestion_pipeline · Lesson 4 of 6 · Previous: transform_and_enrich.py · Next: async_fetch_stage.py

Pipelines get re-run all the time: the scheduler retries a failed job, someone re-runs
yesterday by hand, the same file lands in the inbox twice. The single most important
property of a loader is that **running it twice gives the same result as running it
once**. That's *idempotency*. Without it, every retry risks duplicate rows and
double-counted revenue.

This lesson loads into **SQLite** (in the standard library; module 10 covers storage
in depth) and builds three safety nets:

1. **Upsert by a natural key** (``INSERT ... ON CONFLICT DO UPDATE``): loading the same
   record twice updates one row instead of adding a second.
2. **All-or-nothing per file**: one transaction per file, so a crash halfway leaves
   *nothing* from that file, not half of it.
3. **A checkpoint manifest**: remember which files (by **content hash**) were loaded,
   and skip them next time. The manifest is updated only *after* the data commits, and
   written **atomically** (temp file + ``os.replace``) so a crash can't leave it corrupt.

What you will learn
-------------------
- ``sqlite3`` basics: connections, parameterized queries (``?``, never f-strings: SQL
  injection), ``executemany``, and ``with conn:`` as a transaction.
- ``ON CONFLICT(key) DO UPDATE SET ...`` (upsert) and counting inserts vs updates.
- Why a *content* hash (sha256) beats a file name or timestamp for "have I seen this?".
- Atomic file replacement with ``os.replace``, which is all-or-nothing on one filesystem.
- **Watermarks**: "give me records changed since the last run" with a stored ``max(updated_at)``.
- The order that keeps data and checkpoints consistent: **load, commit, then checkpoint**.

Key concepts
------------
idempotency · natural key · upsert · transaction · atomicity · checkpoint · manifest ·
content hash · atomic write · watermark · at-least-once delivery

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. Basic SQL (``CREATE TABLE``, ``INSERT``, ``SELECT``).
- Nothing to install: ``sqlite3``, ``hashlib``, and ``os`` are standard library.

How to run
----------
::

    python src/lpe/modules/09_data_ingestion_pipeline/src/incremental_and_idempotent.py

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k incremental_and_idempotent

Try it yourself
---------------
1. Swap the order in ``load_file``: write the checkpoint *before* committing the data.
   Simulate a crash between the two. What does the next run do, and what's lost?
2. Make the upsert keep the row with the **newest** ``updated_at`` only (hint: add
   ``WHERE excluded.updated_at > orders.updated_at`` to the ``DO UPDATE``).
3. Open the database file with the ``sqlite3`` command-line shell and run
   ``SELECT status, count(*) FROM orders GROUP BY status;``.

Further reading
---------------
- sqlite3 module:          https://docs.python.org/3/library/sqlite3.html
- SQLite UPSERT:           https://www.sqlite.org/lang_upsert.html
- os.replace (atomic):     https://docs.python.org/3/library/os.html#os.replace
- Maxime Beauchemin, "Functional Data Engineering" (idempotent, reproducible pipelines):
  https://maximebeauchemin.medium.com/functional-data-engineering-a-modern-paradigm-for-batch-data-processing-2327ec32c42a
- OWASP, SQL injection:    https://owasp.org/www-community/attacks/SQL_Injection
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ======================================================================================
# The sink: an SQLite table keyed by order_id
# ======================================================================================

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id    TEXT PRIMARY KEY,          -- the natural key: what makes a row "the same"
    customer_id TEXT NOT NULL,
    amount      TEXT NOT NULL,             -- Decimal stored as text: no float rounding
    status      TEXT NOT NULL,
    updated_at  TEXT NOT NULL,             -- ISO-8601 sorts correctly as text
    source_file TEXT NOT NULL
)
"""

UPSERT = """
INSERT INTO orders (order_id, customer_id, amount, status, updated_at, source_file)
VALUES (:order_id, :customer_id, :amount, :status, :updated_at, :source_file)
ON CONFLICT(order_id) DO UPDATE SET
    customer_id = excluded.customer_id,
    amount      = excluded.amount,
    status      = excluded.status,
    updated_at  = excluded.updated_at,
    source_file = excluded.source_file
"""


def connect(db_path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["order_id"]
    conn.execute(SCHEMA)
    return conn


@dataclass(frozen=True)
class LoadResult:
    inserted: int
    updated: int

    @property
    def total(self) -> int:
        return self.inserted + self.updated


def upsert_orders(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> LoadResult:
    """Caller controls the transaction. Counts inserts vs updates by checking existence first."""
    inserted = updated = 0
    for row in rows:
        exists = conn.execute(
            "SELECT 1 FROM orders WHERE order_id = ?", (row["order_id"],)
        ).fetchone()
        conn.execute(UPSERT, row)  # named parameters: values are never pasted into the SQL
        if exists:
            updated += 1
        else:
            inserted += 1
    return LoadResult(inserted, updated)


def count_rows(conn: sqlite3.Connection) -> int:
    count: int = conn.execute("SELECT count(*) FROM orders").fetchone()[0]
    return count


# ======================================================================================
# Checkpoints: which files are done, written atomically
# ======================================================================================


def file_fingerprint(path: Path) -> str:
    """sha256 of the CONTENT: a renamed copy is recognised, an edited file is not."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):  # stream: big files are fine
            digest.update(block)
    return digest.hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, flush it to disk, then rename over the
    target. Readers see the old file or the new one, never a half-written one."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)  # atomic on the same filesystem
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


@dataclass
class Manifest:
    path: Path

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        data: dict[str, dict[str, Any]] = json.loads(self.path.read_text(encoding="utf-8"))
        return data

    def is_done(self, fingerprint: str) -> bool:
        return fingerprint in self.load()

    def mark_done(self, fingerprint: str, info: dict[str, Any]) -> None:
        entries = self.load()
        entries[fingerprint] = info
        atomic_write_text(self.path, json.dumps(entries, indent=2, sort_keys=True))


# ======================================================================================
# Loading a file: all-or-nothing, then checkpoint
# ======================================================================================


@dataclass(frozen=True)
class FileOutcome:
    file: str
    status: str  # "loaded" | "skipped"
    result: LoadResult | None = None


def read_rows(path: Path) -> Iterator[dict[str, Any]]:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield {**json.loads(line), "source_file": path.name}


def load_file(conn: sqlite3.Connection, manifest: Manifest, path: Path) -> FileOutcome:
    fingerprint = file_fingerprint(path)
    if manifest.is_done(fingerprint):
        return FileOutcome(path.name, "skipped")
    with conn:  # BEGIN ... COMMIT, or ROLLBACK if anything below raises
        result = upsert_orders(conn, read_rows(path))
    # Only after the commit succeeded: a crash before this line means the file is simply
    # loaded again next time, which the upsert makes harmless.
    manifest.mark_done(fingerprint, {"file": path.name, "rows": result.total})
    return FileOutcome(path.name, "loaded", result)


# ======================================================================================
# Watermarks: only records changed since the last run
# ======================================================================================


def read_watermark(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def changed_since(rows: Iterable[dict[str, Any]], watermark: str) -> Iterator[dict[str, Any]]:
    """ISO-8601 timestamps compare correctly as strings."""
    return (row for row in rows if row["updated_at"] > watermark)


@contextmanager
def advancing_watermark(path: Path) -> Generator[list[str], None, None]:
    """Collect the ``updated_at`` values processed; on success, store the maximum."""
    seen: list[str] = []
    yield seen
    if seen:  # only reached if the block didn't raise
        atomic_write_text(path, max(seen))


# ======================================================================================
# Demo
# ======================================================================================


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def order(order_id: str, status: str, updated_at: str, amount: str = "10.00") -> dict[str, Any]:
    return {
        "order_id": order_id,
        "customer_id": "C1",
        "amount": amount,
        "status": status,
        "updated_at": updated_at,
    }


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        conn = connect(folder / "warehouse.db")
        manifest = Manifest(folder / "manifest.json")
        day1 = write_jsonl(
            folder / "orders_day1.jsonl",
            [order("A-1", "new", "2026-11-29T09:00"), order("A-2", "new", "2026-11-29T10:00")],
        )
        day2 = write_jsonl(
            folder / "orders_day2.jsonl",
            [order("A-2", "shipped", "2026-11-30T08:00"), order("A-3", "new", "2026-11-30T09:00")],
        )
        copy_of_day1 = write_jsonl(
            folder / "resent_day1.jsonl",
            json.loads("[" + ",".join(day1.read_text().splitlines()) + "]"),
        )

        for path in (day1, day2, copy_of_day1, day2):
            print(f"{path.name:20} -> {load_file(conn, manifest, path)}")
        print(
            "rows in table:",
            count_rows(conn),
            "| statuses:",
            {
                r["order_id"]: r["status"]
                for r in conn.execute("SELECT * FROM orders ORDER BY order_id")
            },
        )

        print("\n— a file with a bad row halfway through: nothing from it is kept —")
        bad = folder / "orders_bad.jsonl"
        bad.write_text(
            json.dumps(order("A-9", "new", "2026-11-30T10:00")) + "\n" + '{"order_id": "A-10"}\n'
        )
        try:
            load_file(conn, manifest, bad)
        except (sqlite3.Error, KeyError) as err:
            print(f"failed: {type(err).__name__}: {err}")
        print(
            "A-9 in table?",
            conn.execute("SELECT count(*) FROM orders WHERE order_id='A-9'").fetchone()[0] == 1,
            "| manifest entries:",
            len(manifest.load()),
        )

        print("\n— watermark: only rows changed since the last run —")
        watermark_path = folder / "watermark.txt"
        all_rows = [
            order("A-1", "new", "2026-11-29T09:00"),
            order("A-2", "shipped", "2026-11-30T08:00"),
            order("A-3", "paid", "2026-11-30T11:00"),
        ]
        for run in (1, 2):
            with advancing_watermark(watermark_path) as seen:
                todo = list(changed_since(all_rows, read_watermark(watermark_path)))
                seen.extend(r["updated_at"] for r in todo)
            print(
                f"run {run}: processed {[r['order_id'] for r in todo]}, watermark now {read_watermark(watermark_path)!r}"
            )
        conn.close()


if __name__ == "__main__":
    main()
