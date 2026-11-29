"""
Lesson 8 — Files, Paths, and JSON
=================================

Module 00_basics · Lesson 8 of 8 · Previous: error_handling.py · Next module: 01_oop_foundations

What you will learn
-------------------
- ``pathlib.Path`` — the modern, cross-platform way to build and inspect paths.
- Context managers (``with``) that close files even when errors happen.
- Always passing ``encoding="utf-8"`` so code behaves the same on every OS.
- Reading files line by line (lazily) vs all at once.
- Saving and loading JSON, and validating what you loaded.
- Writing to temporary directories so demos and tests never touch your real files.

Key concepts
------------
context managers · text encodings · lazy file iteration · serialization · temp dirs

Prerequisites
-------------
- Python 3.11 or newer.
- Nothing to install: standard library only (``pathlib``, ``json``, ``tempfile``).
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``
  The tests use pytest's built-in ``tmp_path`` fixture.

How to run
----------
::

    python src/lpe/modules/00_basics/src/files_and_paths.py

The demo writes only inside a temporary folder that is deleted afterwards.

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k files

Try it yourself
---------------
1. Write ``append_line(path, line)`` using mode ``"a"``.
2. Make ``load_json`` raise a friendly error when the file does not exist.
3. Write ``word_count(path)`` that never loads the whole file into memory.

Further reading
---------------
- pathlib:              https://docs.python.org/3/library/pathlib.html
- Reading/writing files: https://docs.python.org/3/tutorial/inputoutput.html#reading-and-writing-files
- json:                 https://docs.python.org/3/library/json.html
- pytest tmp_path:      https://docs.pytest.org/en/stable/how-to/tmp_path.html
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any


def write_lines(path: Path, lines: list[str]) -> None:
    """``with`` closes the file even if an error occurs. Always pass an encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for line in lines:
            f.write(f"{line}\n")


def read_lines(path: Path) -> list[str]:
    """Iterating a file object yields lines lazily — fine even for huge files."""
    with path.open(encoding="utf-8") as f:
        return [line.rstrip("\n") for line in f]


def count_non_empty_lines(path: Path) -> int:
    with path.open(encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return data


def find_files(directory: Path, pattern: str = "*.txt") -> list[str]:
    """``rglob`` searches recursively; results are sorted for deterministic output."""
    return sorted(p.relative_to(directory).as_posix() for p in directory.rglob(pattern))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        notes = root / "notes" / "day1.txt"  # ``/`` joins path parts portably
        write_lines(notes, ["learn pathlib", "", "use context managers"])
        print("lines:", read_lines(notes))
        print("non-empty:", count_non_empty_lines(notes))
        print("name / stem / suffix:", notes.name, notes.stem, notes.suffix)

        settings = root / "settings.json"
        save_json(settings, {"debug": True, "retries": 3})
        print("json:", load_json(settings))
        print("txt files:", find_files(root))


if __name__ == "__main__":
    main()
