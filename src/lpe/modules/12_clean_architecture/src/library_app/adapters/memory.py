"""In-memory storage: implements the application's repository and unit-of-work ports with dicts.

Used by tests and demos. Behaves like the SQLite adapter, including rollback: changes made
inside ``with uow:`` are only kept if ``commit()`` is called. (Module 10, lesson 2.)
"""

from __future__ import annotations

import copy
from types import TracebackType
from typing import Self

from ..domain import Book, Isbn, Loan, Member, MemberId


class _State:
    def __init__(self) -> None:
        self.books: dict[Isbn, Book] = {}
        self.members: dict[MemberId, Member] = {}
        self.loans: dict[str, Loan] = {}
        self.loan_counter = 0


class InMemoryBookRepository:
    def __init__(self, state: _State) -> None:
        self._s = state

    def get(self, isbn: Isbn) -> Book | None:
        book = self._s.books.get(isbn)
        return copy.copy(book) if book else None  # callers get a copy, like loading from a DB

    def add(self, book: Book) -> None:
        self._s.books[book.isbn] = copy.copy(book)

    def save(self, book: Book) -> None:
        self._s.books[book.isbn] = copy.copy(book)


class InMemoryMemberRepository:
    def __init__(self, state: _State) -> None:
        self._s = state

    def get(self, member_id: MemberId) -> Member | None:
        member = self._s.members.get(member_id)
        return copy.copy(member) if member else None

    def add(self, member: Member) -> None:
        self._s.members[member.id] = copy.copy(member)


class InMemoryLoanRepository:
    def __init__(self, state: _State) -> None:
        self._s = state

    def next_id(self) -> str:
        self._s.loan_counter += 1
        return f"L{self._s.loan_counter:04d}"

    def add(self, loan: Loan) -> None:
        self._s.loans[loan.id] = loan  # Loan is frozen, so sharing it is safe

    def save(self, loan: Loan) -> None:
        self._s.loans[loan.id] = loan

    def active_for_member(self, member_id: MemberId) -> list[Loan]:
        return sorted(
            (x for x in self._s.loans.values() if x.member_id == member_id and x.is_active),
            key=lambda x: x.id,
        )


class InMemoryUnitOfWork:
    """Works on a deep copy of the state inside ``with``; ``commit()`` makes it the real state."""

    def __init__(self) -> None:
        self._committed = _State()
        self._bind(self._committed)

    def _bind(self, state: _State) -> None:
        self._working = state
        self.books = InMemoryBookRepository(state)
        self.members = InMemoryMemberRepository(state)
        self.loans = InMemoryLoanRepository(state)

    def __enter__(self) -> Self:
        self._bind(copy.deepcopy(self._committed))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._bind(self._committed)  # anything not committed is dropped

    def commit(self) -> None:
        self._committed = self._working
