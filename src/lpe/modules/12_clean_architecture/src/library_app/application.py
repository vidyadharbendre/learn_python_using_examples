"""The application layer: use cases, and the ports they need from the outside world.

A **use case** is one thing a user can do ("borrow a book"). It loads domain objects
through **ports**, asks the domain to apply its rules, saves the result in one
transaction, and then publishes what happened.

**Ports** are Protocols *owned by this layer*: ``Clock``, ``Notifier``, the repositories,
and ``UnitOfWork``. The application says what it needs; adapters (outside) provide it.
That is the Dependency Inversion Principle (02_solid) applied to a whole application.

This module imports from ``domain`` only. It never imports adapters.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import TracebackType
from typing import Protocol, Self

from .domain import (
    Book,
    BookBorrowed,
    BookReturned,
    DomainError,
    DomainEvent,
    Isbn,
    Loan,
    LoanRenewed,
    Member,
    MemberId,
    Money,
    check_can_borrow,
    due_date,
    late_fee,
)

# ======================================================================================
# Ports: what the application needs, described as interfaces
# ======================================================================================


class Clock(Protocol):
    def today(self) -> date: ...


class Notifier(Protocol):
    def notify(self, member_id: MemberId, message: str) -> None: ...


class BookRepository(Protocol):
    def get(self, isbn: Isbn) -> Book | None: ...
    def add(self, book: Book) -> None: ...
    def save(self, book: Book) -> None: ...


class MemberRepository(Protocol):
    def get(self, member_id: MemberId) -> Member | None: ...
    def add(self, member: Member) -> None: ...


class LoanRepository(Protocol):
    def next_id(self) -> str: ...
    def add(self, loan: Loan) -> None: ...
    def save(self, loan: Loan) -> None: ...
    def active_for_member(self, member_id: MemberId) -> list[Loan]: ...


class UnitOfWork(Protocol):
    # Read-only properties: use cases only READ these attributes, and that lets each
    # adapter use its own concrete repository classes (a plain attribute would not).
    @property
    def books(self) -> BookRepository: ...
    @property
    def members(self) -> MemberRepository: ...
    @property
    def loans(self) -> LoanRepository: ...

    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...
    def commit(self) -> None: ...


# ======================================================================================
# Inputs and outputs: plain data, so any adapter (CLI, HTTP, tests) can call use cases
# ======================================================================================


class ApplicationError(Exception):
    pass


class NotFound(ApplicationError):
    pass


class AlreadyExists(ApplicationError):
    pass


@dataclass(frozen=True)
class LoanReceipt:
    loan_id: str
    title: str
    due_on: date


@dataclass(frozen=True)
class ReturnReceipt:
    title: str
    days_late: int
    fee: Money


@dataclass(frozen=True)
class LoanView:
    title: str
    due_on: date
    overdue: bool
    renewals: int


@dataclass(frozen=True)
class MemberSummary:
    name: str
    loans: list[LoanView]
    can_borrow: int


# ======================================================================================
# The use cases
# ======================================================================================


class Library:
    """The application's entry points. Adapters call these methods; nothing else."""

    def __init__(self, uow: UnitOfWork, clock: Clock, notifier: Notifier) -> None:
        self._uow = uow
        self._clock = clock
        self._notifier = notifier

    # --- helpers ----------------------------------------------------------------------

    def _member(self, member_id: MemberId) -> Member:
        member = self._uow.members.get(member_id)
        if member is None:
            raise NotFound(f"no member {member_id}")
        return member

    def _book(self, isbn: Isbn) -> Book:
        book = self._uow.books.get(isbn)
        if book is None:
            raise NotFound(f"no book with ISBN {isbn}")
        return book

    def _active_loan(self, member_id: MemberId, isbn: Isbn) -> Loan:
        for loan in self._uow.loans.active_for_member(member_id):
            if loan.isbn == isbn:
                return loan
        raise NotFound(f"{member_id} has not borrowed {isbn}")

    def _publish(self, events: list[DomainEvent]) -> None:
        """After the commit: never tell anyone about something that was rolled back."""
        for event in events:
            match event:
                case BookBorrowed(member_id, title, due_on):
                    self._notifier.notify(
                        member_id, f"You borrowed {title!r}. Please return it by {due_on}."
                    )
                case BookReturned(member_id, title, days_late, fee) if days_late:
                    self._notifier.notify(
                        member_id,
                        f"Thanks for returning {title!r}: {days_late} day(s) late, fee {fee}.",
                    )
                case BookReturned(member_id, title, _, _):
                    self._notifier.notify(member_id, f"Thanks for returning {title!r} on time.")
                case LoanRenewed(member_id, title, due_on):
                    self._notifier.notify(member_id, f"{title!r} is renewed until {due_on}.")

    # --- commands (change state) ------------------------------------------------------

    def register_member(self, member_id: str, name: str, max_loans: int = 3) -> None:
        with self._uow:
            if self._uow.members.get(MemberId(member_id)) is not None:
                raise AlreadyExists(f"member {member_id} already exists")
            self._uow.members.add(Member(MemberId(member_id), name, max_loans))
            self._uow.commit()

    def add_book(self, isbn: str, title: str, copies: int = 1) -> None:
        with self._uow:
            if self._uow.books.get(Isbn(isbn)) is not None:
                raise AlreadyExists(f"book {isbn} already exists")
            self._uow.books.add(Book(Isbn(isbn), title, copies))
            self._uow.commit()

    def borrow(self, member_id: str, isbn: str) -> LoanReceipt:
        today = self._clock.today()
        with self._uow:
            member = self._member(MemberId(member_id))
            book = self._book(Isbn(isbn))
            check_can_borrow(
                member, self._uow.loans.active_for_member(member.id), book, today
            )  # the rules
            book.check_out()
            loan = Loan(self._uow.loans.next_id(), book.isbn, member.id, today, due_date(today))
            self._uow.books.save(book)
            self._uow.loans.add(loan)
            self._uow.commit()
        self._publish([BookBorrowed(member.id, book.title, loan.due_on)])
        return LoanReceipt(loan.id, book.title, loan.due_on)

    def return_book(self, member_id: str, isbn: str) -> ReturnReceipt:
        today = self._clock.today()
        with self._uow:
            loan = self._active_loan(MemberId(member_id), Isbn(isbn))
            book = self._book(loan.isbn)
            book.check_in()
            days_late = loan.days_late(today)
            self._uow.loans.save(loan.returned(today))
            self._uow.books.save(book)
            self._uow.commit()
        fee = late_fee(days_late)
        self._publish([BookReturned(loan.member_id, book.title, days_late, fee)])
        return ReturnReceipt(book.title, days_late, fee)

    def renew(self, member_id: str, isbn: str) -> LoanReceipt:
        today = self._clock.today()
        with self._uow:
            loan = self._active_loan(MemberId(member_id), Isbn(isbn))
            book = self._book(loan.isbn)
            renewed = loan.renewed(today)  # the domain decides whether that's allowed
            self._uow.loans.save(renewed)
            self._uow.commit()
        self._publish([LoanRenewed(renewed.member_id, book.title, renewed.due_on)])
        return LoanReceipt(renewed.id, book.title, renewed.due_on)

    # --- queries (read only) ----------------------------------------------------------

    def summary(self, member_id: str) -> MemberSummary:
        today = self._clock.today()
        with self._uow:
            member = self._member(MemberId(member_id))
            loans = self._uow.loans.active_for_member(member.id)
            views = []
            for loan in loans:
                book = self._book(loan.isbn)
                views.append(
                    LoanView(book.title, loan.due_on, loan.is_overdue(today), loan.renewals)
                )
        return MemberSummary(member.name, views, can_borrow=member.max_loans - len(loans))


__all__ = [
    "AlreadyExists",
    "ApplicationError",
    "BookRepository",
    "Clock",
    "DomainError",
    "Library",
    "LoanReceipt",
    "LoanRepository",
    "LoanView",
    "MemberRepository",
    "MemberSummary",
    "NotFound",
    "Notifier",
    "ReturnReceipt",
    "UnitOfWork",
]
