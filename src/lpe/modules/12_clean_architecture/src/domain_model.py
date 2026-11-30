"""
Lesson 2 — The Domain Model: Value Objects, Entities, Rules, and Events
=======================================================================

Module 12_clean_architecture · Lesson 2 of 6 · Previous: layers_and_dependency_rule.py · Next: use_cases_and_ports.py

From here on, the lessons walk through ``library_app/``, a small library-lending
application built in layers. This lesson tours its centre:
``library_app/domain.py``. Open it side by side with this file.

The domain is where the *business* lives: what an ISBN is, how many books a member may
borrow, what happens when a book comes back late. It is written in the language a
librarian would use (``check_out``, ``overdue``, ``renew``) and has **no imports from
anything outside the standard library**. That makes it the easiest code to test and the
most stable: frameworks and databases come and go, lending rules rarely do.

What you will learn
-------------------
- **Value objects** (``Isbn``, ``MemberId``, ``Money``): immutable, compared by value,
  and **impossible to create invalid** (the ISBN checksum is checked in
  ``__post_init__``), so the rest of the code never re-validates them.
- **Entities** (``Book``, ``Member``, ``Loan``): things with an identity that change over
  time, each guarding its own invariants (``copies_on_loan`` can't exceed ``copies_total``).
- Choosing mutable vs immutable entities: ``Book.check_out()`` changes the book;
  ``Loan.returned()`` returns a *new* loan. Both are valid styles; immutable is easier
  to reason about.
- A **domain service** (``check_can_borrow``) for a rule that spans several objects, and
  why rule *order* is a business decision.
- **Domain errors** with names from the business (``HasOverdueLoans``), not ``ValueError``.
- **Domain events** (``BookBorrowed``...): facts the domain announces, for other parts of
  the system to react to.

Key concepts
------------
domain model · ubiquitous language · value object · entity · invariant · domain service ·
domain error · domain event · parse, don't validate

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 01_oop_foundations (dataclasses), 04_pydantic_models
  ("parse, don't validate").
- Nothing to install: the domain uses only the standard library (that's the point).

How to run
----------
::

    python src/lpe/modules/12_clean_architecture/src/domain_model.py

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k domain_model

Try it yourself
---------------
1. Add a ``Member.suspended`` flag and make ``check_can_borrow`` refuse suspended members.
   Which rule should come first, "suspended" or "overdue"? Who decides that?
2. Make ``Money`` refuse negative amounts, and add ``Money.__mul__(int)``. Then use it in
   ``late_fee``.
3. Find a place where the domain could have used a plain ``str`` instead of a value
   object. What bug does the value object prevent?

Further reading
---------------
- Martin Fowler, "ValueObject": https://martinfowler.com/bliki/ValueObject.html
- Martin Fowler, "AnemicDomainModel" (why rules belong in the model):
  https://martinfowler.com/bliki/AnemicDomainModel.html
- Eric Evans, *Domain-Driven Design* (2003), chapters 5–6
- ISBN-13 check digit: https://en.wikipedia.org/wiki/ISBN#ISBN-13_check_digit_calculation
"""

from __future__ import annotations

from datetime import date, timedelta

from library_app.domain import (
    Book,
    BookUnavailable,
    DomainError,
    HasOverdueLoans,
    InvalidIsbn,
    Isbn,
    Loan,
    LoanLimitReached,
    Member,
    MemberId,
    Money,
    RenewalNotAllowed,
    check_can_borrow,
    due_date,
    late_fee,
)

DUNE = "978-0-441-01359-3"
EMMA = "9780141439587"
KINDRED = "978-0-8070-8369-7"


def main() -> None:
    print("— value objects —")
    print("  Isbn('978-0-441-01359-3') ==", repr(Isbn(DUNE)), "(stored in one canonical form)")
    print("  equal by value:", Isbn(DUNE) == Isbn("9780441013593"))
    for bad in ("978-0-441-01359-4", "12345"):
        try:
            Isbn(bad)
        except InvalidIsbn as err:
            print("  rejected:", err)
    print("  Money(1250) + Money(75) =", Money(1250) + Money(75))

    print("\n— entities guard their invariants —")
    book = Book(Isbn(DUNE), "Dune", copies_total=1)
    book.check_out()
    print(f"  after check_out: {book.copies_available} available")
    try:
        book.check_out()
    except BookUnavailable as err:
        print("  ", err)
    try:
        Book(Isbn(EMMA), "Emma", copies_total=2, copies_on_loan=3)
    except DomainError as err:
        print("  ", err)

    print("\n— immutable loans: changes return new objects —")
    today = date(2026, 11, 1)
    loan = Loan("L1", Isbn(DUNE), MemberId("m1"), today, due_date(today))
    renewed = loan.renewed(today + timedelta(days=10))
    print(f"  due {loan.due_on} -> renewed to {renewed.due_on} (original unchanged: {loan.due_on})")
    twice = renewed.renewed(today + timedelta(days=30))
    try:
        twice.renewed(today + timedelta(days=50))
    except RenewalNotAllowed as err:
        print("  third renewal:", err)

    print("\n— the lending policy, a rule across several objects —")
    ada = Member(MemberId("m1"), "Ada", max_loans=2)
    kindred = Book(Isbn(KINDRED), "Kindred", copies_total=3)
    late_loan = Loan("L2", Isbn(EMMA), ada.id, date(2026, 10, 1), date(2026, 10, 22))
    for label, loans, on in [
        ("no loans", [], today),
        ("an overdue loan", [late_loan], today),
        ("at the limit", [loan, Loan("L3", Isbn(EMMA), ada.id, today, due_date(today))], today),
    ]:
        try:
            check_can_borrow(ada, loans, kindred, on)
            print(f"  {label:16} -> allowed")
        except (HasOverdueLoans, LoanLimitReached) as err:
            print(f"  {label:16} -> {type(err).__name__}: {err}")

    print("\n— late fees —")
    for days in (0, 3, 100):
        print(f"  {days:3} days late -> {late_fee(days)}")


if __name__ == "__main__":
    main()
