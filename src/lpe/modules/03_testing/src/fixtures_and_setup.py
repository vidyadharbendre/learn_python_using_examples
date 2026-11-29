"""
Lesson 2 — Fixtures: Reusable, Isolated Test Setup
==================================================

Module 03_testing · Lesson 2 of 6 · Previous: pytest_basics.py · Next: parametrize_and_markers.py

    code:  src/lpe/modules/03_testing/src/fixtures_and_setup.py    (this file)
    tests: tests/modules/03_testing/test_fixtures_and_setup.py     (the lesson)

Most tests need some setup: an object in a known state, a file on disk, an environment
variable. Copy-pasting that setup into every test is noisy and fragile. A pytest
**fixture** is a function that builds that setup; a test asks for it simply by naming it
as a parameter, and pytest calls it for you (this is dependency injection again, see
02_solid/dependency_inversion.py).

What you will learn
-------------------
- ``@pytest.fixture`` and requesting fixtures by parameter name.
- Fixtures that use other fixtures (composition).
- ``yield`` fixtures: setup before ``yield``, teardown after, run even if the test fails.
- **Factory fixtures** that return a function, for "give me one with these values".
- Fixture **scope** (``function``, ``module``, ``session``) and why the default is safest.
- **Parametrized fixtures**: run every test that uses it once per value.
- Built-in fixtures: ``tmp_path`` (a fresh folder), ``capsys`` (captured print output),
  ``monkeypatch`` (temporarily change env vars, attributes, dict items).
- Where shared fixtures go: ``conftest.py`` (discovered automatically, never imported).

Key concepts
------------
fixtures · test isolation · setup/teardown · scope · built-in fixtures · conftest.py

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 00_basics/files_and_paths.py (``pathlib``, ``csv``).
- pytest (dev extras). List every available fixture with ``python -m pytest --fixtures``.

How to run
----------
::

    python src/lpe/modules/03_testing/src/fixtures_and_setup.py

How to test
-----------
::

    python -m pytest tests/modules/03_testing/test_fixtures_and_setup.py -v
    python -m pytest tests/modules/03_testing/test_fixtures_and_setup.py -v --setup-show

``--setup-show`` prints when each fixture is set up and torn down: run it once, it makes
scope click.

Try it yourself
---------------
1. Change the ``catalog`` fixture to ``scope="module"`` but make it return a *list*, and
   have one test append to it. Which other test breaks? (This is why shared fixtures
   should be immutable.)
2. Add a ``member_with_loans`` fixture built on ``stocked_library``.
3. Move the ``library`` fixture into a ``conftest.py`` next to the test file. Nothing
   needs to import it: confirm the tests still pass.

Further reading
---------------
- How to use fixtures:      https://docs.pytest.org/en/stable/how-to/fixtures.html
- Fixtures reference:       https://docs.pytest.org/en/stable/reference/fixtures.html
- Built-in fixtures list:   https://docs.pytest.org/en/stable/reference/fixtures.html#built-in-fixtures
- monkeypatch:              https://docs.pytest.org/en/stable/how-to/monkeypatch.html
- tmp_path:                 https://docs.pytest.org/en/stable/how-to/tmp_path.html
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Book:
    isbn: str
    title: str
    author: str


class LibraryError(Exception):
    pass


class Library:
    def __init__(self, name: str = "City Library") -> None:
        self.name = name
        self._books: dict[str, Book] = {}
        self._loans: dict[str, str] = {}  # isbn -> member

    def add(self, book: Book) -> None:
        if book.isbn in self._books:
            raise LibraryError(f"duplicate isbn {book.isbn}")
        self._books[book.isbn] = book

    def borrow(self, isbn: str, member: str) -> Book:
        if isbn not in self._books:
            raise LibraryError(f"unknown isbn {isbn}")
        if isbn in self._loans:
            raise LibraryError(f"{self._books[isbn].title!r} is already on loan")
        self._loans[isbn] = member
        return self._books[isbn]

    def give_back(self, isbn: str) -> None:
        if self._loans.pop(isbn, None) is None:
            raise LibraryError(f"{isbn} is not on loan")

    def available(self) -> list[Book]:
        return sorted(
            (b for isbn, b in self._books.items() if isbn not in self._loans),
            key=lambda b: b.title,
        )

    def loans_for(self, member: str) -> list[str]:
        return sorted(isbn for isbn, who in self._loans.items() if who == member)

    def __len__(self) -> int:
        return len(self._books)


def load_books_csv(path: Path) -> list[Book]:
    """Read ``isbn,title,author`` rows (with a header line) into Books."""
    with path.open(newline="", encoding="utf-8") as f:
        return [Book(r["isbn"], r["title"], r["author"]) for r in csv.DictReader(f)]


def library_from_env() -> Library:
    """Real code often reads config from environment variables. Tests use monkeypatch."""
    return Library(name=os.environ.get("LIBRARY_NAME", "City Library"))


def print_report(library: Library) -> None:
    print(f"== {library.name}: {len(library)} books ==")
    for book in library.available():
        print(f"available: {book.title} by {book.author}")


def main() -> None:
    library = library_from_env()
    for book in (
        Book("111", "Dune", "Frank Herbert"),
        Book("222", "Emma", "Jane Austen"),
        Book("333", "Beloved", "Toni Morrison"),
    ):
        library.add(book)
    library.borrow("222", "ada")
    print_report(library)
    print("ada has:", library.loans_for("ada"))


if __name__ == "__main__":
    main()
