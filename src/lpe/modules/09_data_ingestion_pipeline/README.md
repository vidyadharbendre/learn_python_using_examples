# 09_data_ingestion_pipeline — Getting Messy Data In, Correctly and Repeatably

The tenth module in the learning path. Most data that matters arrives from somewhere
else: partner CSV exports, JSON dumps, supplier APIs. **Ingestion** is the job of
getting it into your system *correctly* (bad records never slip in silently),
*completely* (nothing is lost), and *repeatably* (re-running is harmless). This module
builds such a pipeline stage by stage, then combines the stages into one job.

```
            ┌──────────── quarantine/ (bad records + reasons) ◄──────────┐
            │                                                            │
 sources ─► read (stream) ─► validate ─► transform/enrich ─► load (upsert, per-file transaction) ─► warehouse
 csv/jsonl/   lesson 1        lesson 2     lesson 3            lesson 4                               (SQLite)
 json/gz/API  lesson 5 (async API stage)                       └─► checkpoint (manifest) ─► run report
                                                                   lesson 4                  lesson 6
```

## Goals

By the end of this module you should be able to:

- Read CSV, JSON Lines, JSON, and gzip files as **streams**, with every record's origin.
- Validate records with pydantic, **quarantine** the bad ones with reasons, and stop a
  run when the reject rate breaks an **error budget**.
- Write transformations as small, composable, testable **generator stages**.
- Load **idempotently** (upserts, content-hash checkpoints, atomic writes, watermarks),
  so retries and re-runs never duplicate data.
- Ingest from a paginated API with a **staged async pipeline** and bounded queues.
- Build and test an end-to-end job whose counts **reconcile**: every row is accounted for.

## The pipeline properties that matter

| Property | What it means | How it's achieved | Lesson |
|---|---|---|---|
| **Streaming** | Memory doesn't grow with file size | generators, `islice`, bounded queues | 1, 3, 5 |
| **Provenance** | Every record knows where it came from | `file:line` carried through each stage | 1, 2 |
| **Nothing lost** | Every input row is loaded, quarantined, or counted as a duplicate | dead-letter files, reconciliation | 2, 6 |
| **Fail safe** | A broken file doesn't half-load, and a mostly-bad file doesn't load at all | transaction per file, error budget | 2, 4, 6 |
| **Idempotent** | Running twice = running once | natural-key upserts, content-hash manifest | 4, 6 |
| **Incremental** | Only new or changed data is processed | manifests, watermarks | 4 |
| **Observable** | You can tell what happened in a run | counters, run report JSON | 2, 3, 5, 6 |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–08** | Generators and files (00), pydantic (04), patterns (05), asyncio (06), httpx/tenacity (07) | earlier module READMEs |
| **Python 3.11+** | `TaskGroup`, `datetime.UTC`, `typing.Self` | `python3 --version` |
| **Basic SQL** | `CREATE TABLE`, `INSERT`, `SELECT` (lessons 4 and 6 use SQLite) | [SQLite tutorial](https://www.sqlitetutorial.net/) |

**Nothing extra to install**: `csv`, `json`, `gzip`, `sqlite3`, and `hashlib` are in the
standard library, and pydantic, httpx, and tenacity are project dependencies.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_09_data_ingestion_pipeline.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`reading_sources.py`](src/reading_sources.py) | order exports: CSV with a BOM, JSONL, JSON, a 100k-row `.gz` | generator readers, `csv.DictReader`, `utf-8-sig`, `gzip.open`, `islice`, factory by extension |
| 2 | [`validate_and_quarantine.py`](src/validate_and_quarantine.py) | bank transactions with decimal commas and odd dates | pydantic `before` validators, `Accepted`/`Rejected`, dead-letter JSONL, error budget |
| 3 | [`transform_and_enrich.py`](src/transform_and_enrich.py) | card transactions: dedupe, convert to EUR, categorise | generator stages, `pipeline()` with `reduce`, `chunked`, aggregation, `groupby`'s pitfall |
| 4 | [`incremental_and_idempotent.py`](src/incremental_and_idempotent.py) | daily order files into SQLite | `sqlite3`, `ON CONFLICT DO UPDATE`, transactions, sha256 manifest, `os.replace`, watermarks |
| 5 | [`async_fetch_stage.py`](src/async_fetch_stage.py) | copying a supplier's product catalogue from an API | async generator pagination, `Queue(maxsize)`, worker pool, sentinel shutdown, batching, retries |
| 6 | [`pipeline_in_practice.py`](src/pipeline_in_practice.py) | partner payment files: inbox to warehouse | all of the above + folder lifecycle, reconciliation, run reports, `argparse` CLI |

## How to study each lesson

1. **Read** the header, then run the demo and match each line of output to the code:
   ```bash
   python src/lpe/modules/09_data_ingestion_pipeline/src/validate_and_quarantine.py
   ```
2. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k incremental_and_idempotent -v
   ```
3. **Run lesson 6 on your own folder** and inspect what it leaves behind:
   ```bash
   mkdir -p /tmp/payments/inbox && cp my_payments.csv /tmp/payments/inbox/
   python src/lpe/modules/09_data_ingestion_pipeline/src/pipeline_in_practice.py --base-dir /tmp/payments
   ls -R /tmp/payments && sqlite3 /tmp/payments/warehouse.db "SELECT * FROM payments;"
   ```
4. **Break it on purpose**: corrupt a file, re-send one, kill the run halfway (Ctrl+C),
   and check that the properties in the table above still hold.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a library-loans pipeline

Create `src/loans_pipeline_kata.py` and tests in `tests/modules/`:

1. **Read** loan events from CSV and JSONL files (`loan_id, member_id, book_isbn, event, at`),
   where `event` is `borrowed` or `returned`.
2. **Validate**: ISBN-13 with a correct check digit, a timestamp in ISO-8601 or `dd/mm/yyyy HH:MM`,
   and a known `event`. Quarantine everything else, with an error budget of 10%.
3. **Transform**: dedupe by `(loan_id, event)`, and reject a `returned` event that comes
   before its `borrowed` event.
4. **Load** into SQLite with upserts so each loan has one row (`borrowed_at`, `returned_at`).
5. **Incremental**: a content-hash manifest, and a watermark for "events since the last run".
6. **Report**: per-file counts that reconcile, and the number of overdue loans (out over 21 days).
7. Test idempotency (run twice, same database), atomicity (a bad file leaves no rows), and
   reconciliation for every file.

## Notes and common pitfalls

- **Open CSV files with `newline=""`**, and use `encoding="utf-8-sig"` to drop the BOM
  Excel adds; otherwise your first column is called `"﻿id"`.
- **Never `list()` a big source "just to count it".** Stream it: `sum(1 for _ in records)`.
- **A JSON array can't stream**; JSON Lines can. Prefer JSONL for large exports.
- **Don't guess ambiguous data.** Is `03/04/2026` March 4 or April 3? Is `1,234` one
  thousand or 1.234? Reject or require a format, and quarantine what doesn't match.
- **Never silently drop records.** Every row must be loaded, quarantined, or counted.
- **Use parameterized SQL** (`?` or `:name`), never f-strings: SQL injection and
  quoting bugs both disappear.
- **Commit the data first, then the checkpoint.** The reverse order can lose data after a crash.
- **Checkpoint by content hash, not by file name or timestamp**: names get reused, and
  re-sent files get new timestamps.
- **Write state files atomically** (temp file + `os.replace`), or a crash can corrupt them.
- **`dataclasses.asdict()` mangles a `Counter`** (keys become `(key, value)` tuples).
  Use a plain `dict` in dataclasses you serialise (lesson 6 shows this).
- **`itertools.groupby` only groups consecutive items.** Sort first, or use a `defaultdict`.
- **Store money as `Decimal` (text in SQLite)**, not floats. Module 10 goes deeper into storage.

## Further reading

- [Python `csv` module](https://docs.python.org/3/library/csv.html) and [`sqlite3`](https://docs.python.org/3/library/sqlite3.html)
- [JSON Lines](https://jsonlines.org/)
- [David Beazley: Generator Tricks for Systems Programmers](https://www.dabeaz.com/generators/)
- [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html)
- [Maxime Beauchemin: Functional Data Engineering](https://maximebeauchemin.medium.com/functional-data-engineering-a-modern-paradigm-for-batch-data-processing-2327ec32c42a)
- Martin Kleppmann: *Designing Data-Intensive Applications* (2017), chapters 10–11
- Next: [`10_storage_caching`](../10_storage_caching/README.md)
