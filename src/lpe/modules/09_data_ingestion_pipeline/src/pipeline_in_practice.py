"""
Lesson 6 — A Pipeline in Practice: Inbox to Warehouse, Safely and Repeatably
============================================================================

Module 09_data_ingestion_pipeline · Lesson 6 of 6 · Previous: async_fetch_stage.py · Next module: 10_storage_caching

Partners drop payment files into an **inbox** folder: CSV from one, JSON Lines from
another, sometimes the same file twice, sometimes a broken one. Every few minutes a job
must load them into the **warehouse** (SQLite), so that finance can query totals in EUR.
This lesson builds that job by combining the whole module::

    inbox/*.csv|*.jsonl
      │  for each file (oldest first):
      ├─ already loaded (same content hash)?  ──► archive/   status "duplicate"
      ├─ read (stream)          ─ broken file ──► failed/    status "failed"
      ├─ validate each record   ─ bad record  ──► quarantine/<file>.rejected.jsonl
      ├─ dedupe within the file, convert to EUR (unknown currency = rejected)
      ├─ upsert into the warehouse, ONE transaction per file
      ├─ error budget exceeded? ─ roll back   ──► failed/    status "failed"
      └─ commit ─► record in manifest ─► archive/   status "loaded"
    then: write a JSON run report (atomically) to reports/

Every design choice from lessons 1–5 shows up here, and the tests check the properties
that matter: **re-running is harmless**, **nothing is lost** (every input row is either
loaded or quarantined), and **a bad file never half-loads**.

What you will learn
-------------------
- Organising a pipeline as small functions plus a driver (``run_pipeline``), configured
  by one ``PipelineConfig`` object, so tests can point it at a ``tmp_path``.
- A folder lifecycle (inbox, archive, failed, quarantine) that makes the state of every
  file visible to humans.
- Streaming records *into* an open transaction and deciding at the end whether to commit
  (error budget) or roll back.
- **Reconciliation**: ``rows_read == loaded + rejected + duplicates_in_file``, for every
  file. If that equation fails, the pipeline has a bug.
- A machine-readable run report: what a scheduler, dashboard, or on-call engineer reads.

Key concepts
------------
end-to-end pipeline · file lifecycle · idempotency · atomicity per file · quarantine ·
error budget · reconciliation · run report · configuration object

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5 (each idea here is explained there in full).
- pydantic (a project dependency). Everything else is standard library.

How to run
----------
::

    # demo: builds a temporary inbox with sample files and runs the pipeline twice
    python src/lpe/modules/09_data_ingestion_pipeline/src/pipeline_in_practice.py

    # or run it on a folder of your own (creates archive/, failed/, ... inside it):
    python src/lpe/modules/09_data_ingestion_pipeline/src/pipeline_in_practice.py --base-dir /path/to/folder

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k pipeline_in_practice

Try it yourself
---------------
1. Add a ``.json`` (array) reader. Which other functions had to change? (Ideally: none.)
2. Add a ``--dry-run`` flag that validates and reports but rolls back every file.
3. Add ``SELECT currency, sum(CAST(amount_eur AS REAL)) FROM payments GROUP BY currency``
   as a "daily totals" step. Why is ``CAST(... AS REAL)`` risky for money, and what
   would you do instead? (Module 10 discusses storage choices.)
4. Run two copies of the pipeline at the same time on the same inbox. What can go wrong?
   (Hint: a lock file, or moving each file to ``processing/`` first.)

Further reading
---------------
- "The Unix philosophy" applied to pipelines (small tools, plain files):
  https://en.wikipedia.org/wiki/Unix_philosophy
- Martin Kleppmann, *Designing Data-Intensive Applications*, chapter 10 (batch processing)
- Data reconciliation: https://en.wikipedia.org/wiki/Data_reconciliation
- argparse tutorial:   https://docs.python.org/3/howto/argparse.html
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

# ======================================================================================
# Configuration
# ======================================================================================

DEFAULT_RATES = {
    "EUR": Decimal("1"),
    "USD": Decimal("0.92"),
    "GBP": Decimal("1.17"),
    "INR": Decimal("0.011"),
}


@dataclass(frozen=True)
class PipelineConfig:
    base_dir: Path
    rates_to_eur: Mapping[str, Decimal] = field(default_factory=lambda: dict(DEFAULT_RATES))
    max_reject_rate: float = 0.2
    min_sample: int = 5

    @property
    def inbox(self) -> Path:
        return self.base_dir / "inbox"

    @property
    def archive(self) -> Path:
        return self.base_dir / "archive"

    @property
    def failed(self) -> Path:
        return self.base_dir / "failed"

    @property
    def quarantine(self) -> Path:
        return self.base_dir / "quarantine"

    @property
    def reports(self) -> Path:
        return self.base_dir / "reports"

    @property
    def manifest(self) -> Path:
        return self.base_dir / "state" / "manifest.json"

    @property
    def database(self) -> Path:
        return self.base_dir / "warehouse.db"

    def ensure_folders(self) -> None:
        for folder in (
            self.inbox,
            self.archive,
            self.failed,
            self.quarantine,
            self.reports,
            self.manifest.parent,
        ):
            folder.mkdir(parents=True, exist_ok=True)


# ======================================================================================
# Read (lesson 1, condensed)
# ======================================================================================


class SourceFormatError(Exception):
    pass


def read_records(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yields (line, record). Supports .csv and .jsonl."""
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, restkey="__extra__")
            for row in reader:
                if "__extra__" in row or None in row.values():
                    raise SourceFormatError(
                        f"{path.name}:{reader.line_num}: wrong number of columns"
                    )
                yield reader.line_num, dict(row)
    elif path.suffix == ".jsonl":
        with path.open(encoding="utf-8-sig") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError as err:
                    raise SourceFormatError(f"{path.name}:{number}: invalid JSON") from err
                if not isinstance(data, dict):
                    raise SourceFormatError(f"{path.name}:{number}: expected an object")
                yield number, data
    else:
        raise SourceFormatError(f"{path.name}: unsupported file type {path.suffix!r}")


# ======================================================================================
# Validate (lesson 2, condensed)
# ======================================================================================


class Payment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", str_strip_whitespace=True)

    payment_id: str = Field(pattern=r"^P-\d{4,}$")
    partner: str = Field(min_length=1)
    amount: Decimal = Field(gt=0, decimal_places=2)
    currency: Literal["EUR", "USD", "GBP", "INR", "JPY"]  # JPY is valid, but we may have no rate
    paid_on: date

    @field_validator("amount", mode="before")
    @classmethod
    def decimal_comma(cls, value: Any) -> Any:
        if isinstance(value, str) and value.count(",") == 1 and "." not in value:
            return value.replace(",", ".")
        return value

    @field_validator("currency", mode="before")
    @classmethod
    def upper(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value


def describe(err: ValidationError) -> list[dict[str, str]]:
    return [
        {"field": ".".join(map(str, e["loc"])) or "<record>", "type": e["type"], "msg": e["msg"]}
        for e in err.errors()
    ]


# ======================================================================================
# Load (lesson 4, condensed)
# ======================================================================================

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id  TEXT PRIMARY KEY,
    partner     TEXT NOT NULL,
    amount      TEXT NOT NULL,
    currency    TEXT NOT NULL,
    amount_eur  TEXT NOT NULL,
    paid_on     TEXT NOT NULL,
    source_file TEXT NOT NULL,
    loaded_at   TEXT NOT NULL
)
"""
UPSERT = """
INSERT INTO payments VALUES (:payment_id, :partner, :amount, :currency, :amount_eur, :paid_on, :source_file, :loaded_at)
ON CONFLICT(payment_id) DO UPDATE SET
    partner = excluded.partner, amount = excluded.amount, currency = excluded.currency,
    amount_eur = excluded.amount_eur, paid_on = excluded.paid_on,
    source_file = excluded.source_file, loaded_at = excluded.loaded_at
"""


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write_json(path: Path, data: Any) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True, default=str)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


# ======================================================================================
# The per-file job and the driver
# ======================================================================================

Status = Literal["loaded", "duplicate", "failed"]


@dataclass
class FileReport:
    file: str
    status: Status = "failed"
    rows_read: int = 0
    loaded: int = 0
    inserted: int = 0
    updated: int = 0
    rejected: int = 0
    duplicates_in_file: int = 0
    error: str = ""
    # A plain dict, not a Counter: dataclasses.asdict() rebuilds a Counter from (key, value)
    # pairs, which Counter COUNTS as items, turning every key into a tuple.
    rejection_types: dict[str, int] = field(default_factory=dict)

    def reconciles(self) -> bool:
        """Every row read is accounted for exactly once."""
        return (
            self.status != "loaded"
            or self.rows_read == self.loaded + self.rejected + self.duplicates_in_file
        )


class ErrorBudgetExceeded(Exception):
    pass


@dataclass
class _FileJob:
    """Processes one file inside one open transaction. Raises to trigger a rollback."""

    config: PipelineConfig
    conn: sqlite3.Connection
    path: Path
    report: FileReport
    loaded_at: str

    def reject(
        self, dead_letters: Any, line: int, raw: dict[str, Any], errors: list[dict[str, str]]
    ) -> None:
        self.report.rejected += 1
        for e in errors:
            key = f"{e['field']}:{e['type']}"
            self.report.rejection_types[key] = self.report.rejection_types.get(key, 0) + 1
        dead_letters.write(
            json.dumps({"origin": f"{self.path.name}:{line}", "errors": errors, "raw": raw}) + "\n"
        )

    def run(self) -> None:
        seen: set[str] = set()
        quarantine_path = self.config.quarantine / f"{self.path.name}.rejected.jsonl"
        try:
            with quarantine_path.open("w", encoding="utf-8") as dead_letters:
                for line, raw in read_records(self.path):
                    self.report.rows_read += 1
                    try:
                        payment = Payment.model_validate(raw)
                    except ValidationError as err:
                        self.reject(dead_letters, line, raw, describe(err))
                        continue
                    if payment.payment_id in seen:
                        self.report.duplicates_in_file += 1
                        continue
                    seen.add(payment.payment_id)
                    rate = self.config.rates_to_eur.get(payment.currency)
                    if rate is None:
                        self.reject(
                            dead_letters,
                            line,
                            raw,
                            [
                                {
                                    "field": "currency",
                                    "type": "no_rate",
                                    "msg": f"no EUR rate for {payment.currency}",
                                }
                            ],
                        )
                        continue
                    self.upsert(payment, rate)
        finally:
            if self.report.rejected == 0:
                quarantine_path.unlink(missing_ok=True)  # no empty quarantine files
        self.check_budget()

    def upsert(self, payment: Payment, rate: Decimal) -> None:
        exists = self.conn.execute(
            "SELECT 1 FROM payments WHERE payment_id = ?", (payment.payment_id,)
        ).fetchone()
        row = payment.model_dump(mode="json") | {
            "amount_eur": str(
                (payment.amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
            ),
            "source_file": self.path.name,
            "loaded_at": self.loaded_at,
        }
        self.conn.execute(UPSERT, row)
        self.report.loaded += 1
        if exists:
            self.report.updated += 1
        else:
            self.report.inserted += 1

    def check_budget(self) -> None:
        total = self.report.rows_read
        rate = self.report.rejected / total if total else 0.0
        if total >= self.config.min_sample and rate > self.config.max_reject_rate:
            raise ErrorBudgetExceeded(
                f"{self.report.rejected}/{total} rows rejected ({rate:.0%} > {self.config.max_reject_rate:.0%})"
            )


def process_file(
    config: PipelineConfig, conn: sqlite3.Connection, path: Path, loaded_at: str
) -> FileReport:
    report = FileReport(path.name)
    digest = fingerprint(path)
    if digest in load_manifest(config.manifest):
        report.status = "duplicate"
        shutil.move(path, config.archive / f"{path.name}.duplicate")
        return report
    try:
        with conn:  # one transaction for the whole file: all rows, or none
            _FileJob(config, conn, path, report, loaded_at).run()
    except (SourceFormatError, ErrorBudgetExceeded, sqlite3.Error) as err:
        report.status, report.error = "failed", f"{type(err).__name__}: {err}"
        report.loaded = report.inserted = report.updated = 0  # rolled back
        shutil.move(path, config.failed / path.name)
        return report
    manifest = load_manifest(config.manifest)  # only after the commit succeeded
    manifest[digest] = {"file": path.name, "loaded_at": loaded_at, "rows": report.loaded}
    atomic_write_json(config.manifest, manifest)
    shutil.move(path, config.archive / path.name)
    report.status = "loaded"
    return report


@dataclass
class RunReport:
    started_at: str
    files: list[FileReport] = field(default_factory=list)

    @property
    def totals(self) -> dict[str, int]:
        keys = ("rows_read", "loaded", "inserted", "updated", "rejected", "duplicates_in_file")
        totals = {key: sum(getattr(f, key) for f in self.files) for key in keys}
        return totals | dict(Counter(f"files_{f.status}" for f in self.files))

    @property
    def ok(self) -> bool:
        return all(f.status != "failed" for f in self.files) and all(
            f.reconciles() for f in self.files
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at,
            "ok": self.ok,
            "totals": self.totals,
            "files": [asdict(f) for f in self.files],
        }


def run_pipeline(config: PipelineConfig, now: datetime | None = None) -> RunReport:
    config.ensure_folders()
    started = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    run = RunReport(started)
    inbox_files = sorted(
        (p for p in config.inbox.iterdir() if p.is_file() and not p.name.startswith(".")),
        key=lambda p: (p.stat().st_mtime, p.name),  # oldest first: later files win on conflicts
    )
    conn = sqlite3.connect(config.database)
    try:
        conn.execute(SCHEMA)
        for path in inbox_files:
            run.files.append(process_file(config, conn, path, started))
    finally:
        conn.close()
    report_name = f"run_{started.replace(':', '')}_{uuid.uuid4().hex[:6]}.json"  # unique, even within one second
    atomic_write_json(config.reports / report_name, run.to_dict())
    return run


# ======================================================================================
# Demo and command line
# ======================================================================================


def write_demo_inbox(inbox: Path) -> None:
    inbox.mkdir(parents=True, exist_ok=True)
    files = {
        "01_acme.csv": (
            "payment_id,partner,amount,currency,paid_on\n"
            "P-0001,acme,19.99,EUR,2026-11-29\n"
            "P-0002,acme,12,50,usd,2026-11-29\n"  # unquoted decimal comma = an extra column: the whole file is broken
        ),
        "02_globex.csv": (
            "payment_id,partner,amount,currency,paid_on\n"
            'P-0101,globex,"12,50",usd,2026-11-29\n'  # decimal comma, lowercase currency
            "P-0102,globex,40.00,GBP,2026-11-30\n"
            "P-0102,globex,40.00,GBP,2026-11-30\n"  # duplicate row inside the file
            "P-0103,globex,-5.00,EUR,2026-11-30\n"  # negative amount -> quarantined
            "P-0104,globex,9000,JPY,2026-11-30\n"  # valid, but no exchange rate -> quarantined
            "P-0105,globex,7.25,INR,2026-11-30\n"
        ),
        "03_initech.jsonl": (
            '{"payment_id": "P-0201", "partner": "initech", "amount": "100.00", "currency": "EUR", "paid_on": "2026-11-30"}\n'
            '{"payment_id": "P-0102", "partner": "globex", "amount": "41.00", "currency": "GBP", "paid_on": "2026-11-30"}\n'
        ),
        "04_umbrella.jsonl": "".join(
            f'{{"payment_id": "P-03{i:02d}", "amount": "oops"}}\n' for i in range(10)
        ),
    }
    for offset, (name, text) in enumerate(files.items()):
        path = inbox / name
        path.write_text(text, encoding="utf-8")
        os.utime(
            path, (1_800_000_000 + offset, 1_800_000_000 + offset)
        )  # a fixed, increasing mtime


def print_run(run: RunReport) -> None:
    for f in run.files:
        detail = (
            f.error
            or f"read={f.rows_read} loaded={f.loaded} (new {f.inserted}, updated {f.updated}) rejected={f.rejected} dup={f.duplicates_in_file}"
        )
        print(f"  {f.file:20} {f.status:9} {detail}")
    print("  totals:", run.totals, "| ok:", run.ok)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Load partner payment files from an inbox into SQLite."
    )
    parser.add_argument(
        "--base-dir", type=Path, help="folder containing inbox/ (default: a temporary demo folder)"
    )
    args = parser.parse_args(argv)

    if args.base_dir:
        print_run(run_pipeline(PipelineConfig(args.base_dir)))
        return
    with tempfile.TemporaryDirectory() as tmp:
        config = PipelineConfig(
            Path(tmp), max_reject_rate=0.4
        )  # tolerate up to 40% bad rows per file
        write_demo_inbox(config.inbox)
        print("run 1:")
        print_run(run_pipeline(config))
        print("\nthe same partner re-sends a file, run 2:")
        shutil.copy(config.archive / "03_initech.jsonl", config.inbox / "03_initech_resent.jsonl")
        print_run(run_pipeline(config))

        conn = sqlite3.connect(config.database)
        rows = conn.execute(
            "SELECT payment_id, amount, currency, amount_eur, source_file FROM payments ORDER BY payment_id"
        ).fetchall()
        conn.close()
        print("\nwarehouse:")
        for row in rows:
            print("  ", row)
        print("quarantine files:", sorted(p.name for p in config.quarantine.iterdir()))
        print("failed files:    ", sorted(p.name for p in config.failed.iterdir()))
        print("reports:         ", len(list(config.reports.iterdir())))


if __name__ == "__main__":
    main(sys.argv[1:])
