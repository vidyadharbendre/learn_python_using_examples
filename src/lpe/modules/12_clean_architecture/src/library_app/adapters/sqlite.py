"""SQLite storage: implements the same ports as ``memory``, persisting to a file.

Notice what lives here and nowhere else: SQL, table layouts, and the **mapping** between
rows and domain objects (``_book_from_row``...). The domain has no idea it is stored.
(Module 10 covers the SQLite details: transactions, constraints, migrations.)
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from types import TracebackType
from typing import Self

from ..domain import Book, Isbn, Loan, Member, MemberId

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    isbn           TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    copies_total   INTEGER NOT NULL CHECK (copies_total >= 1),
    copies_on_loan INTEGER NOT NULL CHECK (copies_on_loan BETWEEN 0 AND copies_total)
);
CREATE TABLE IF NOT EXISTS members (
    id        TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    max_loans INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS loans (
    id          TEXT PRIMARY KEY,
    isbn        TEXT NOT NULL REFERENCES books(isbn),
    member_id   TEXT NOT NULL REFERENCES members(id),
    borrowed_on TEXT NOT NULL,
    due_on      TEXT NOT NULL,
    returned_on TEXT,
    renewals    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_loans_member_active ON loans(member_id) WHERE returned_on IS NULL;
"""


def _book_from_row(row: sqlite3.Row) -> Book:
    return Book(Isbn(row["isbn"]), row["title"], row["copies_total"], row["copies_on_loan"])


def _loan_from_row(row: sqlite3.Row) -> Loan:
    return Loan(
        id=row["id"],
        isbn=Isbn(row["isbn"]),
        member_id=MemberId(row["member_id"]),
        borrowed_on=date.fromisoformat(row["borrowed_on"]),
        due_on=date.fromisoformat(row["due_on"]),
        returned_on=date.fromisoformat(row["returned_on"]) if row["returned_on"] else None,
        renewals=row["renewals"],
    )


def _loan_params(loan: Loan) -> dict[str, object]:
    return {
        "id": loan.id,
        "isbn": str(loan.isbn),
        "member_id": str(loan.member_id),
        "borrowed_on": loan.borrowed_on.isoformat(),
        "due_on": loan.due_on.isoformat(),
        "returned_on": loan.returned_on.isoformat() if loan.returned_on else None,
        "renewals": loan.renewals,
    }


class SqliteBookRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, isbn: Isbn) -> Book | None:
        row = self._conn.execute("SELECT * FROM books WHERE isbn = ?", (str(isbn),)).fetchone()
        return _book_from_row(row) if row else None

    def add(self, book: Book) -> None:
        self._conn.execute(
            "INSERT INTO books VALUES (?, ?, ?, ?)",
            (str(book.isbn), book.title, book.copies_total, book.copies_on_loan),
        )

    def save(self, book: Book) -> None:
        self._conn.execute(
            "UPDATE books SET title = ?, copies_total = ?, copies_on_loan = ? WHERE isbn = ?",
            (book.title, book.copies_total, book.copies_on_loan, str(book.isbn)),
        )


class SqliteMemberRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, member_id: MemberId) -> Member | None:
        row = self._conn.execute("SELECT * FROM members WHERE id = ?", (str(member_id),)).fetchone()
        return Member(MemberId(row["id"]), row["name"], row["max_loans"]) if row else None

    def add(self, member: Member) -> None:
        self._conn.execute(
            "INSERT INTO members VALUES (?, ?, ?)", (str(member.id), member.name, member.max_loans)
        )


class SqliteLoanRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def next_id(self) -> str:
        count: int = self._conn.execute("SELECT count(*) FROM loans").fetchone()[0]
        return f"L{count + 1:04d}"

    def add(self, loan: Loan) -> None:
        self._conn.execute(
            "INSERT INTO loans VALUES (:id, :isbn, :member_id, :borrowed_on, :due_on, :returned_on, :renewals)",
            _loan_params(loan),
        )

    def save(self, loan: Loan) -> None:
        self._conn.execute(
            "UPDATE loans SET due_on = :due_on, returned_on = :returned_on, renewals = :renewals WHERE id = :id",
            _loan_params(loan),
        )

    def active_for_member(self, member_id: MemberId) -> list[Loan]:
        rows = self._conn.execute(
            "SELECT * FROM loans WHERE member_id = ? AND returned_on IS NULL ORDER BY id",
            (str(member_id),),
        ).fetchall()
        return [_loan_from_row(r) for r in rows]


class SqliteUnitOfWork:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._conn = sqlite3.connect(path, isolation_level=None)  # explicit transactions
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self.books = SqliteBookRepository(self._conn)
        self.members = SqliteMemberRepository(self._conn)
        self.loans = SqliteLoanRepository(self._conn)

    def __enter__(self) -> Self:
        self._conn.execute("BEGIN")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._conn.in_transaction:  # not committed: an error, or a forgotten commit()
            self._conn.execute("ROLLBACK")

    def commit(self) -> None:
        self._conn.execute("COMMIT")

    def close(self) -> None:
        self._conn.close()
