"""Lesson 2 tests — fixtures.

Code under test: src/lpe/modules/03_testing/src/fixtures_and_setup.py

What this file demonstrates, top to bottom:
1. A simple fixture, requested by naming it as a test parameter.
2. Fixtures built from other fixtures.
3. A factory fixture (returns a function).
4. A module-scoped fixture holding immutable shared data.
5. A ``yield`` fixture with teardown, built on the built-in ``tmp_path``.
6. A parametrized fixture: every test using it runs once per value.
7. Built-in fixtures: ``capsys`` and ``monkeypatch``.

Run:  python -m pytest tests/modules/03_testing/test_fixtures_and_setup.py -v --setup-show
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSON = (
    Path(__file__).resolve().parents[3] / "src/lpe/modules/03_testing/src/fixtures_and_setup.py"
)


def load(path: Path) -> ModuleType:
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # required by @dataclass
    spec.loader.exec_module(module)
    return module


lib = load(LESSON)


# --- 1. A simple fixture ---------------------------------------------------------------


@pytest.fixture
def library() -> Any:
    """A brand-new, empty Library. Default scope="function": every test gets its own."""
    return lib.Library("Test Library")


def test_new_library_is_empty(library: Any) -> None:
    assert len(library) == 0
    assert library.available() == []


def test_each_test_gets_a_fresh_library(library: Any) -> None:
    # If fixtures were shared, books added by other tests would show up here.
    library.add(lib.Book("1", "A", "X"))
    assert len(library) == 1


# --- 2. Fixtures using fixtures --------------------------------------------------------


@pytest.fixture(scope="module")
def catalog() -> tuple[Any, ...]:
    """Built once per test FILE. Safe to share because a tuple of frozen Books can't change."""
    return (
        lib.Book("111", "Dune", "Frank Herbert"),
        lib.Book("222", "Emma", "Jane Austen"),
        lib.Book("333", "Beloved", "Toni Morrison"),
    )


@pytest.fixture
def stocked_library(library: Any, catalog: tuple[Any, ...]) -> Any:
    """Composes two fixtures: a fresh library filled from the shared catalog."""
    for book in catalog:
        library.add(book)
    return library


def test_available_books_are_sorted_by_title(stocked_library: Any) -> None:
    titles = [b.title for b in stocked_library.available()]
    assert titles == ["Beloved", "Dune", "Emma"]


def test_borrowed_book_is_no_longer_available(stocked_library: Any) -> None:
    stocked_library.borrow("111", "ada")
    assert "Dune" not in [b.title for b in stocked_library.available()]
    assert stocked_library.loans_for("ada") == ["111"]


def test_cannot_borrow_a_book_twice(stocked_library: Any) -> None:
    stocked_library.borrow("111", "ada")
    with pytest.raises(lib.LibraryError, match="already on loan"):
        stocked_library.borrow("111", "grace")


def test_give_back_makes_book_available_again(stocked_library: Any) -> None:
    stocked_library.borrow("222", "ada")
    stocked_library.give_back("222")
    assert len(stocked_library.available()) == 3
    with pytest.raises(lib.LibraryError, match="not on loan"):
        stocked_library.give_back("222")


# --- 3. Factory fixture ----------------------------------------------------------------


@pytest.fixture
def make_book() -> Callable[..., Any]:
    """Return a builder with sensible defaults; tests override only what they care about."""
    counter = iter(range(1000, 9999))

    def _make(title: str = "Untitled", author: str = "Anon", isbn: str | None = None) -> Any:
        return lib.Book(isbn or str(next(counter)), title, author)

    return _make


def test_duplicate_isbn_is_rejected(library: Any, make_book: Callable[..., Any]) -> None:
    library.add(make_book(isbn="42"))
    with pytest.raises(lib.LibraryError, match="duplicate"):
        library.add(make_book(title="Other", isbn="42"))


def test_factory_gives_unique_isbns(library: Any, make_book: Callable[..., Any]) -> None:
    for _ in range(3):
        library.add(make_book())
    assert len(library) == 3


# --- 4/5. yield fixture with teardown, using tmp_path ---------------------------------


@pytest.fixture
def books_csv(tmp_path: Path) -> Iterator[Path]:
    """tmp_path is a fresh, empty directory per test (pytest cleans old ones up)."""
    path = tmp_path / "books.csv"
    path.write_text(
        "isbn,title,author\n111,Dune,Frank Herbert\n222,Emma,Jane Austen\n", encoding="utf-8"
    )
    yield path  # <- the test runs here
    # Teardown: runs after the test, even if it failed. Close connections, delete files...
    path.unlink(missing_ok=True)


def test_load_books_from_csv(books_csv: Path) -> None:
    books = lib.load_books_csv(books_csv)
    assert [b.title for b in books] == ["Dune", "Emma"]
    assert books[0] == lib.Book("111", "Dune", "Frank Herbert")


# --- 6. Parametrized fixture -----------------------------------------------------------


@pytest.fixture(params=["ada", "grace", "linus"])
def member(request: pytest.FixtureRequest) -> str:
    """Every test that uses `member` runs three times, once per name."""
    value: str = request.param
    return value


def test_any_member_can_borrow(stocked_library: Any, member: str) -> None:
    stocked_library.borrow("333", member)
    assert stocked_library.loans_for(member) == ["333"]


# --- 7. Built-in fixtures: capsys and monkeypatch --------------------------------------


def test_print_report_output(stocked_library: Any, capsys: pytest.CaptureFixture[str]) -> None:
    lib.print_report(stocked_library)
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "== Test Library: 3 books =="
    assert out[1] == "available: Beloved by Toni Morrison"


def test_library_name_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIBRARY_NAME", "Night Owl Library")  # undone after the test
    assert lib.library_from_env().name == "Night Owl Library"


def test_library_name_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIBRARY_NAME", raising=False)
    assert lib.library_from_env().name == "City Library"


def test_fixtures_and_setup_demo_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("LIBRARY_NAME", raising=False)
    lib.main()
    assert "ada has: ['222']" in capsys.readouterr().out
