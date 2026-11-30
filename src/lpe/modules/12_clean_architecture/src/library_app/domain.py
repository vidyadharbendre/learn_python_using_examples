"""The domain layer: the library's concepts and rules, and nothing else.

No database, no HTTP, no clock, no printing. Everything here is plain Python, so it is
fast to test and easy to read, and it would survive replacing every framework around it.

Contents
--------
- Value objects (immutable, compared by value): ``Isbn``, ``MemberId``, ``Money``.
- Entities (have an identity and a lifecycle): ``Book``, ``Member``, ``Loan``.
- The lending policy: who may borrow what, for how long, and what lateness costs.
- Domain events: facts that happened (``BookBorrowed``, ``BookReturned``, ``LoanRenewed``).
- Domain errors: rule violations, named in the language of the library.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

LOAN_PERIOD = timedelta(days=21)
MAX_RENEWALS = 2
LATE_FEE_PER_DAY_CENTS = 25
LATE_FEE_CAP_CENTS = 1000

# ======================================================================================
# Errors: one class per broken rule, so callers (and tests) can tell them apart
# ======================================================================================


class DomainError(Exception):
    """A business rule was broken. Adapters translate these into exit codes, HTTP 409s, ..."""


class InvalidIsbn(DomainError):
    pass


class BookUnavailable(DomainError):
    pass


class LoanLimitReached(DomainError):
    pass


class HasOverdueLoans(DomainError):
    pass


class AlreadyBorrowed(DomainError):
    pass


class RenewalNotAllowed(DomainError):
    pass


# ======================================================================================
# Value objects
# ======================================================================================


@dataclass(frozen=True)
class Isbn:
    """An ISBN-13. Invalid values can't even be created: "parse, don't validate"."""

    value: str

    def __post_init__(self) -> None:
        digits = self.value.replace("-", "").replace(" ", "")
        if len(digits) != 13 or not digits.isdigit():
            raise InvalidIsbn(f"{self.value!r} is not 13 digits")
        checksum = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits[:12]))
        if (10 - checksum % 10) % 10 != int(digits[12]):
            raise InvalidIsbn(f"{self.value!r} has a wrong check digit")
        object.__setattr__(self, "value", digits)  # store one canonical form

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class MemberId:
    value: str

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise DomainError("member id cannot be empty")

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, order=True)
class Money:
    cents: int

    def __add__(self, other: Money) -> Money:
        return Money(self.cents + other.cents)

    def __str__(self) -> str:
        return f"{self.cents // 100}.{self.cents % 100:02d}"


# ======================================================================================
# Entities
# ======================================================================================


@dataclass
class Book:
    """A title the library owns ``copies_total`` copies of."""

    isbn: Isbn
    title: str
    copies_total: int
    copies_on_loan: int = 0

    def __post_init__(self) -> None:
        if self.copies_total < 1:
            raise DomainError("a book needs at least one copy")
        if not 0 <= self.copies_on_loan <= self.copies_total:
            raise DomainError("copies on loan must be between 0 and the number of copies")

    @property
    def copies_available(self) -> int:
        return self.copies_total - self.copies_on_loan

    def check_out(self) -> None:
        if self.copies_available == 0:
            raise BookUnavailable(f"all {self.copies_total} copies of {self.title!r} are on loan")
        self.copies_on_loan += 1

    def check_in(self) -> None:
        if self.copies_on_loan == 0:
            raise DomainError(f"no copies of {self.title!r} are on loan")
        self.copies_on_loan -= 1


@dataclass
class Member:
    id: MemberId
    name: str
    max_loans: int = 3


@dataclass(frozen=True)
class Loan:
    id: str
    isbn: Isbn
    member_id: MemberId
    borrowed_on: date
    due_on: date
    returned_on: date | None = None
    renewals: int = 0

    @property
    def is_active(self) -> bool:
        return self.returned_on is None

    def days_late(self, on: date) -> int:
        return max(0, (on - self.due_on).days)

    def is_overdue(self, today: date) -> bool:
        return self.is_active and today > self.due_on

    def returned(self, on: date) -> Loan:
        if not self.is_active:
            raise DomainError(f"loan {self.id} was already returned")
        return replace(self, returned_on=on)

    def renewed(self, today: date) -> Loan:
        if not self.is_active:
            raise RenewalNotAllowed("a returned loan can't be renewed")
        if self.is_overdue(today):
            raise RenewalNotAllowed("overdue loans can't be renewed; return the book first")
        if self.renewals >= MAX_RENEWALS:
            raise RenewalNotAllowed(f"already renewed {MAX_RENEWALS} times")
        return replace(self, due_on=self.due_on + LOAN_PERIOD, renewals=self.renewals + 1)


# ======================================================================================
# The lending policy (a "domain service": a rule that involves several objects)
# ======================================================================================


def check_can_borrow(member: Member, active_loans: list[Loan], book: Book, today: date) -> None:
    """Raise the first rule that forbids this loan. Order matters: it decides which reason
    the member is told."""
    if any(loan.is_overdue(today) for loan in active_loans):
        raise HasOverdueLoans(f"{member.name} has overdue loans; return them first")
    if any(loan.isbn == book.isbn for loan in active_loans):
        raise AlreadyBorrowed(f"{member.name} already has {book.title!r}")
    if len(active_loans) >= member.max_loans:
        raise LoanLimitReached(f"{member.name} already has {member.max_loans} books")
    if book.copies_available == 0:
        raise BookUnavailable(f"all copies of {book.title!r} are on loan")


def due_date(borrowed_on: date) -> date:
    return borrowed_on + LOAN_PERIOD


def late_fee(days_late: int) -> Money:
    return Money(min(days_late * LATE_FEE_PER_DAY_CENTS, LATE_FEE_CAP_CENTS))


# ======================================================================================
# Domain events: things that happened, for others (notifications, audit) to react to
# ======================================================================================


@dataclass(frozen=True)
class BookBorrowed:
    member_id: MemberId
    title: str
    due_on: date


@dataclass(frozen=True)
class BookReturned:
    member_id: MemberId
    title: str
    days_late: int
    fee: Money


@dataclass(frozen=True)
class LoanRenewed:
    member_id: MemberId
    title: str
    due_on: date


DomainEvent = BookBorrowed | BookReturned | LoanRenewed
