"""
Lesson 3 — Use Cases and Ports: The Application Layer
=====================================================

Module 12_clean_architecture · Lesson 3 of 6 · Previous: domain_model.py · Next: adapters_and_composition.py

The domain knows the rules but not the *story*: "a member borrows a book" means load
the member and the book, check the rules, update the book, create a loan, save both in
one transaction, then send a confirmation. That story is a **use case**, and it lives in
``library_app/application.py``. Open it side by side with this file.

A use case needs things from the outside world: storage, a clock, a way to notify people.
It doesn't import them. It declares **ports**, Protocols that say *what* it needs
(``UnitOfWork``, ``Clock``, ``Notifier``), and receives implementations from outside.
This lesson plugs in small hand-written fakes to show that anything satisfying the port
works, and to test the use cases' behaviour precisely.

What you will learn
-------------------
- The shape of a use case: **load -> decide (domain) -> save (one transaction) ->
  publish**. ``Library.borrow`` is the template.
- **Ports are owned by the application**: the application defines ``Notifier``; an email
  adapter implements it. (Not the other way round: that's the dependency inversion.)
- **Publish after commit**: if saving fails, no confirmation is sent for a loan that
  doesn't exist. A test proves it with a failing unit of work.
- **Commands vs queries**: ``borrow`` changes state and returns a small receipt;
  ``summary`` only reads. Keeping them apart (CQS) keeps both simple.
- Plain **input and output data** (strings in, ``LoanReceipt`` out), so the CLI, an HTTP
  API, and tests can all call the same use case.
- Domain errors (``HasOverdueLoans``) vs application errors (``NotFound``).

Key concepts
------------
use case · application service · port · driven vs driving side · transaction boundary ·
publish after commit · command-query separation · test double · spy

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 10_storage_caching lesson 2 (unit of work).
  03_testing (fakes, spies).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/12_clean_architecture/src/use_cases_and_ports.py

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k use_cases_and_ports

Try it yourself
---------------
1. Add a ``reserve(member_id, isbn)`` use case: when every copy is out, the member joins a
   waiting list, and ``return_book`` notifies the first person waiting. Which layer holds
   the waiting list rule, and which port did you need to add?
2. Write a ``SlowClock`` fake that advances one day per call. Which use case would
   behave strangely if it called ``clock.today()`` twice? (That's why ``borrow`` calls
   it exactly once.)
3. Add a query ``overdue_report()`` listing every overdue loan. Does it need a new
   repository method? Should it use the domain objects, or can a query read data directly?

Further reading
---------------
- Percival & Gregory, *Architecture Patterns with Python*, ch. 4 "Service Layer":
  https://www.cosmicpython.com/book/chapter_04_service_layer.html
- Martin Fowler, "CommandQuerySeparation": https://martinfowler.com/bliki/CommandQuerySeparation.html
- Hexagonal architecture, "driving" and "driven" ports:
  https://alistair.cockburn.us/hexagonal-architecture/
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from library_app.adapters.memory import InMemoryUnitOfWork
from library_app.application import Library, NotFound
from library_app.domain import DomainError, Isbn, MemberId

DUNE, EMMA = "9780441013593", "9780141439587"

# ======================================================================================
# Hand-written test doubles: each one satisfies a port, nothing more
# ======================================================================================


@dataclass
class ManualClock:
    """A Clock: "today" is whatever the test says."""

    current: date

    def today(self) -> date:
        return self.current


@dataclass
class SpyNotifier:
    """A Notifier that remembers every message."""

    messages: list[str] = field(default_factory=list)

    def notify(self, member_id: MemberId, message: str) -> None:
        self.messages.append(f"{member_id}: {message}")


class CommitFails(Exception):
    pass


class FlakyUnitOfWork(InMemoryUnitOfWork):
    """A UnitOfWork whose commit() can be made to fail, like a database going away."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_next_commit = False
        self.commits = 0

    def commit(self) -> None:
        if self.fail_next_commit:
            self.fail_next_commit = False
            raise CommitFails("database connection lost")
        self.commits += 1
        super().commit()


def build() -> tuple[Library, FlakyUnitOfWork, ManualClock, SpyNotifier]:
    uow, clock, notifier = FlakyUnitOfWork(), ManualClock(date(2026, 11, 1)), SpyNotifier()
    library = Library(uow, clock, notifier)  # the use cases only see the ports
    library.register_member("m1", "Ada", max_loans=2)
    library.add_book(DUNE, "Dune", copies=1)
    library.add_book(EMMA, "Emma", copies=2)
    return library, uow, clock, notifier


def main() -> None:
    library, uow, clock, notifier = build()

    print("— a command: borrow —")
    receipt = library.borrow("m1", DUNE)
    print("  receipt:", receipt)
    print("  notified:", notifier.messages[-1])

    print("\n— a query: summary (reads only, changes nothing) —")
    commits_before = uow.commits
    print("  ", library.summary("m1"))
    print("   commits during the query:", uow.commits - commits_before)

    print("\n— errors: domain rules vs application errors —")
    for action, args in (
        ("borrow", ("m1", DUNE)),
        ("borrow", ("nobody", DUNE)),
        ("return_book", ("m1", EMMA)),
    ):
        try:
            getattr(library, action)(*args)
        except DomainError as err:
            print(f"  {action}{args}: rule -> {type(err).__name__}: {err}")
        except NotFound as err:
            print(f"  {action}{args}: application -> NotFound: {err}")

    print("\n— publish only after a successful commit —")
    uow.fail_next_commit = True
    sent_before = len(notifier.messages)
    try:
        library.borrow("m1", EMMA)
    except CommitFails as err:
        print(f"  commit failed ({err}); messages sent: {len(notifier.messages) - sent_before}")
    emma = uow.books.get(Isbn(EMMA))
    assert emma is not None
    print("  Emma copies on loan after the failed commit:", emma.copies_on_loan, "(rolled back)")

    print("\n— time passes (the clock is a port, so tests control it) —")
    clock.current += timedelta(days=30)
    print("  ", library.summary("m1").loans)
    print("  ", library.return_book("m1", DUNE))
    print("  notified:", notifier.messages[-1])


if __name__ == "__main__":
    main()
