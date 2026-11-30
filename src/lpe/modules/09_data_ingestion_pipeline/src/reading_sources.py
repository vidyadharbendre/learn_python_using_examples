"""
Lesson 1 — Reading Sources as Streams: CSV, JSON Lines, JSON, and gzip
=======================================================================

Module 09_data_ingestion_pipeline · Lesson 1 of 6 · Previous module: 08_fastapi_service · Next: validate_and_quarantine.py

**Data ingestion** means getting data from where it is (files, exports, APIs) into where
you need it (a database, a report), *correctly*, *repeatably*, and without falling over
when the data is messy. This module builds a pipeline stage by stage::

    read ─► validate ─► transform ─► load      (+ quarantine for bad records,
    (1)       (2)          (3)        (4)         checkpoints for re-runs)

Stage one is reading. The key idea is **streaming**: a reader is a *generator* that
yields one record at a time, so a 10 GB file uses as little memory as a 10 KB one, and
the next stage can start before the file has been fully read.

What you will learn
-------------------
- Generator readers: ``read_csv``, ``read_jsonl``, ``read_json_array``, all yielding
  ``SourceRecord`` objects that carry their **origin** (file and line), so any error
  later can say exactly where the bad data came from.
- CSV details that bite: open with ``newline=""``, the UTF-8 **BOM** from Excel exports
  (``encoding="utf-8-sig"``), other delimiters, and rows with too many/few columns.
- JSON Lines (one JSON object per line) vs a JSON array: why JSONL streams and an array
  doesn't.
- Reading ``.gz`` files transparently with ``gzip.open`` (same code, compressed input).
- One entry point, ``read_any(path)``, that picks the reader from the file extension
  (the Factory idea from 05_design_patterns).
- Proving it streams: reading only the first 3 records of a large file with
  ``itertools.islice`` touches only the start of the file.

Key concepts
------------
streaming · generators · lazy evaluation · provenance (where a record came from) ·
CSV dialects · BOM · JSON Lines · compression · factory by file extension

Prerequisites
-------------
- Python 3.11 or newer. 00_basics (files_and_paths.py, comprehensions_and_generators.py).
- Nothing to install: ``csv``, ``json``, ``gzip``, and ``pathlib`` are standard library.

How to run
----------
::

    python src/lpe/modules/09_data_ingestion_pipeline/src/reading_sources.py

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k reading_sources

Try it yourself
---------------
1. Add ``read_tsv`` (tab-separated) by reusing ``read_csv``. How small can it be?
2. Make ``read_jsonl`` skip blank lines and lines starting with ``#``.
3. Generate a 1,000,000-row CSV and compare ``sum(1 for _ in read_csv(path))`` with
   ``len(list(read_csv(path)))`` using ``tracemalloc``. Which uses less memory, and why?

Further reading
---------------
- csv module:          https://docs.python.org/3/library/csv.html
- JSON Lines format:   https://jsonlines.org/
- gzip module:         https://docs.python.org/3/library/gzip.html
- Generators (PEP 255): https://peps.python.org/pep-0255/
- itertools.islice:    https://docs.python.org/3/library/itertools.html#itertools.islice
"""

from __future__ import annotations

import csv
import gzip
import itertools
import json
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

# ======================================================================================
# What every reader yields: the raw data plus where it came from
# ======================================================================================


@dataclass(frozen=True)
class SourceRecord:
    data: dict[str, Any]
    source: str  # file name
    line: int  # line (JSONL), row (CSV, counting the header as line 1), or index (JSON array)

    @property
    def origin(self) -> str:
        return f"{self.source}:{self.line}"


class SourceFormatError(Exception):
    """The file itself is broken (not just one bad value): e.g. a malformed CSV row."""


def _open_text(path: Path) -> IO[str]:
    """Open plain or gzip-compressed text the same way. ``utf-8-sig`` drops a BOM if present."""
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8-sig", newline="")
    return path.open(
        "r", encoding="utf-8-sig", newline=""
    )  # newline="": let csv handle line endings


def _base_suffix(path: Path) -> str:
    """data.csv -> .csv, data.csv.gz -> .csv"""
    return Path(path.stem).suffix if path.suffix == ".gz" else path.suffix


# ======================================================================================
# Readers: each is a generator, so nothing is read until someone asks for a record
# ======================================================================================


def read_csv(path: Path, delimiter: str = ",") -> Iterator[SourceRecord]:
    with _open_text(path) as handle:
        reader = csv.DictReader(handle, delimiter=delimiter, restkey="__extra__")
        if reader.fieldnames is None:
            return  # empty file: no header, no records
        for row in reader:
            line = reader.line_num
            if "__extra__" in row:  # more values than headers
                raise SourceFormatError(
                    f"{path.name}:{line}: {len(row['__extra__'])} more value(s) than columns"
                )
            if any(value is None for value in row.values()):  # fewer values than headers
                raise SourceFormatError(f"{path.name}:{line}: fewer values than columns")
            yield SourceRecord(dict(row), path.name, line)


def read_jsonl(path: Path) -> Iterator[SourceRecord]:
    """One JSON object per line: each line can be parsed (and fail) on its own."""
    with _open_text(path) as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError as err:
                raise SourceFormatError(
                    f"{path.name}:{line_number}: invalid JSON ({err.msg})"
                ) from err
            if not isinstance(data, dict):
                raise SourceFormatError(
                    f"{path.name}:{line_number}: expected an object, got {type(data).__name__}"
                )
            yield SourceRecord(data, path.name, line_number)


def read_json_array(path: Path) -> Iterator[SourceRecord]:
    """A JSON array must be parsed WHOLE before the first item is available: it can't
    stream. Fine for small files; prefer JSON Lines for big ones."""
    with _open_text(path) as handle:
        try:
            items = json.load(handle)
        except json.JSONDecodeError as err:
            raise SourceFormatError(f"{path.name}: invalid JSON ({err.msg})") from err
    if not isinstance(items, list):
        raise SourceFormatError(f"{path.name}: expected a JSON array")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise SourceFormatError(f"{path.name}[{index}]: expected an object")
        yield SourceRecord(item, path.name, index)


Reader = Callable[[Path], Iterator[SourceRecord]]
READERS: dict[str, Reader] = {".csv": read_csv, ".jsonl": read_jsonl, ".json": read_json_array}


def read_any(path: Path) -> Iterator[SourceRecord]:
    """Pick the reader from the extension; ``.gz`` works for every format."""
    suffix = _base_suffix(path)
    if suffix not in READERS:
        raise SourceFormatError(
            f"{path.name}: unsupported format {suffix!r} (supported: {sorted(READERS)})"
        )
    return READERS[suffix](path)


# ======================================================================================
# Demo data
# ======================================================================================


def write_sample_files(folder: Path) -> list[Path]:
    """Creates the kinds of files you meet in practice, including an Excel-style BOM."""
    csv_path = folder / "orders.csv"
    csv_path.write_text(
        "﻿order_id,customer,amount,currency\r\n"  # BOM + Windows line endings
        'A-1,"Lovelace, Ada",19.99,EUR\r\n'  # a quoted comma
        "A-2,Lin,5.00,USD\r\n",
        encoding="utf-8",
    )
    jsonl_path = folder / "orders.jsonl"
    jsonl_path.write_text(
        '{"order_id": "B-1", "customer": "Grace", "amount": "12.50", "currency": "GBP"}\n'
        "\n"
        '{"order_id": "B-2", "customer": "Alan", "amount": "7", "currency": "EUR"}\n',
        encoding="utf-8",
    )
    json_path = folder / "orders.json"
    json_path.write_text(
        json.dumps([{"order_id": "C-1", "customer": "Edsger", "amount": "3.10", "currency": "EUR"}])
    )
    gz_path = folder / "orders_archive.jsonl.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as handle:
        handle.writelines(
            json.dumps(
                {"order_id": f"Z-{i}", "customer": "Bulk", "amount": "1.00", "currency": "EUR"}
            )
            + "\n"
            for i in range(1, 100_001)
        )
    return [csv_path, jsonl_path, json_path, gz_path]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        paths = write_sample_files(Path(tmp))
        for path in paths[:3]:
            print(f"— {path.name} —")
            for record in read_any(path):
                print(f"  {record.origin:16} {record.data}")

        archive = paths[3]
        first_three = list(itertools.islice(read_any(archive), 3))  # stops reading after 3
        print(f"— {archive.name} ({archive.stat().st_size:,} bytes compressed) —")
        print("  first 3 only:", [r.data["order_id"] for r in first_three])
        print("  total records (streamed, one at a time):", sum(1 for _ in read_any(archive)))

        broken = Path(tmp) / "broken.csv"
        broken.write_text("order_id,amount\nA-9,1.00,EXTRA\n")
        try:
            list(read_any(broken))
        except SourceFormatError as err:
            print("error:", err)
        try:
            read_any(Path(tmp) / "orders.xlsx")
        except SourceFormatError as err:
            print("error:", err)


if __name__ == "__main__":
    main()
