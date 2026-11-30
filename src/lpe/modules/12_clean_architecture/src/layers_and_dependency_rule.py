"""
Lesson 1 — Layers and the Dependency Rule: From a Ball of Mud to Clean Architecture
====================================================================================

Module 12_clean_architecture · Lesson 1 of 6 · Previous module: 11_observability · Next: domain_model.py

Every module so far taught a technique. This last module is about **where code goes**,
so that a codebase stays easy to change after hundreds of features. The answer most
experienced teams converge on goes by several names (clean architecture, hexagonal
architecture, ports and adapters, onion architecture), and they all share one rule:

    **The dependency rule: source code dependencies point inwards, toward the business
    rules. Inner layers know nothing about outer layers.**

::

    ┌───────────────────────────── adapters (frameworks, DB, CLI, HTTP, email) ───────┐
    │   ┌───────────────── application (use cases + ports) ──────────────────┐        │
    │   │   ┌────────── domain (entities, rules) ──────────┐                 │        │
    │   │   │   knows nothing about anything outside it    │  <── imports ── │ <──    │
    │   │   └───────────────────────────────────────────────┘                 │        │
    │   └─────────────────────────────────────────────────────────────────────┘        │
    └───────────────────────────────────────────────────────────────────────────────────┘
                composition root (bootstrap): the one place that wires it all together

This lesson shows a realistic "ball of mud" function and the same feature rebuilt in
layers, in one file, so you can compare them side by side. Lessons 2–6 then walk through
``library_app/``, a real multi-file package built this way.

What you will learn
-------------------
- The four kinds of code mixed together in typical code: **business rules**,
  **orchestration** (the steps of a use case), **I/O details** (SQL, email, clock), and
  **wiring** (which implementation to use).
- Separating them into **domain**, **application** (with **ports**), **adapters**, and a
  **composition root**.
- Why the rule makes code testable (no database or SMTP server in unit tests), replaceable
  (swap SQLite for PostgreSQL), and readable (rules aren't buried in plumbing).
- This is the Dependency Inversion Principle (02_solid lesson 5), applied to a whole app.

Key concepts
------------
layered architecture · dependency rule · domain · use case · port · adapter ·
composition root · hexagonal architecture · separation of concerns

Prerequisites
-------------
- Python 3.11 or newer. 02_solid (especially DIP). 10_storage_caching lesson 2
  (repository, unit of work). Modules 00–11 in general.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/12_clean_architecture/src/layers_and_dependency_rule.py

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k layers_and_dependency_rule

Try it yourself
---------------
1. Add a rule: a person may book at most 2 workshops on the same day. Implement it in
   BOTH versions. In which one could you write the test without a database?
2. Add an ``SmsSender`` adapter next to ``RecordingEmailSender``. Which files/sections
   change? (Only an adapter and the composition root.)
3. In the "ball of mud" version, how would you test "the workshop is full" without
   creating a database file and filling it with rows?

Further reading
---------------
- Robert C. Martin, "The Clean Architecture":
  https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html
- Alistair Cockburn, "Hexagonal architecture" (ports and adapters):
  https://alistair.cockburn.us/hexagonal-architecture/
- Percival & Gregory, *Architecture Patterns with Python*: https://www.cosmicpython.com/
- Martin Fowler, "PresentationDomainDataLayering":
  https://martinfowler.com/bliki/PresentationDomainDataLayering.html
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

# ======================================================================================
# BEFORE: a "ball of mud". Rules, SQL, email, and the clock in one function.
# ======================================================================================

SENT_EMAILS_BAD: list[str] = []  # stands in for smtplib.SMTP(...).send_message(...)


def book_seat_bad(conn: sqlite3.Connection, workshop_id: int, email: str) -> str:
    row = conn.execute(
        "SELECT title, capacity, starts_on FROM workshops WHERE id = ?", (workshop_id,)
    ).fetchone()
    if row is None:
        return "error: no such workshop"
    title, capacity, starts_on = row
    if date.fromisoformat(starts_on) <= date.today():  # hidden dependency on the real clock
        return "error: too late to book"
    taken = conn.execute(
        "SELECT count(*) FROM bookings WHERE workshop_id = ?", (workshop_id,)
    ).fetchone()[0]
    if taken >= capacity:  # the business rule, between two SQL statements
        return "error: full"
    conn.execute("INSERT INTO bookings (workshop_id, email) VALUES (?, ?)", (workshop_id, email))
    conn.commit()
    SENT_EMAILS_BAD.append(f"to {email}: you're booked on {title}")  # and an email, too
    return "ok"


# ======================================================================================
# AFTER: the same feature in layers
# ======================================================================================

# --- 1. DOMAIN: the rules. Pure Python: no SQL, no email, no clock. ----------------------


class BookingRefused(Exception):
    pass


@dataclass
class Workshop:
    id: int
    title: str
    capacity: int
    starts_on: date
    attendees: list[str] = field(default_factory=list)

    def book(self, email: str, today: date) -> None:
        """All the rules about booking, in one readable place."""
        if self.starts_on <= today:
            raise BookingRefused("too late to book")
        if email in self.attendees:
            raise BookingRefused("already booked")
        if len(self.attendees) >= self.capacity:
            raise BookingRefused("full")
        self.attendees.append(email)


# --- 2. APPLICATION: the use case, plus the PORTS (interfaces) it needs ----------------


class WorkshopRepository(Protocol):  # a port: "something that can load and save workshops"
    def get(self, workshop_id: int) -> Workshop | None: ...
    def save(self, workshop: Workshop) -> None: ...


class EmailSender(Protocol):  # a port
    def send(self, to: str, message: str) -> None: ...


class Clock(Protocol):  # a port: even "today" comes from outside
    def today(self) -> date: ...


class WorkshopNotFound(Exception):
    pass


@dataclass
class BookSeat:
    """The use case: load, let the domain decide, save, then notify."""

    workshops: WorkshopRepository
    email: EmailSender
    clock: Clock

    def __call__(self, workshop_id: int, email: str) -> None:
        workshop = self.workshops.get(workshop_id)
        if workshop is None:
            raise WorkshopNotFound(workshop_id)
        workshop.book(email, self.clock.today())  # may raise BookingRefused
        self.workshops.save(workshop)
        self.email.send(email, f"you're booked on {workshop.title}")


# --- 3. ADAPTERS: implementations of the ports (outside world) -------------------------


class SqliteWorkshopRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, workshop_id: int) -> Workshop | None:
        row = self._conn.execute(
            "SELECT id, title, capacity, starts_on FROM workshops WHERE id = ?", (workshop_id,)
        ).fetchone()
        if row is None:
            return None
        emails = [
            r[0]
            for r in self._conn.execute(
                "SELECT email FROM bookings WHERE workshop_id = ? ORDER BY rowid", (workshop_id,)
            )
        ]
        return Workshop(row[0], row[1], row[2], date.fromisoformat(row[3]), emails)

    def save(self, workshop: Workshop) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM bookings WHERE workshop_id = ?", (workshop.id,))
            self._conn.executemany(
                "INSERT INTO bookings (workshop_id, email) VALUES (?, ?)",
                [(workshop.id, e) for e in workshop.attendees],
            )


@dataclass
class InMemoryWorkshopRepository:
    workshops: dict[int, Workshop] = field(default_factory=dict)

    def get(self, workshop_id: int) -> Workshop | None:
        return self.workshops.get(workshop_id)

    def save(self, workshop: Workshop) -> None:
        self.workshops[workshop.id] = workshop


@dataclass
class RecordingEmailSender:
    sent: list[str] = field(default_factory=list)

    def send(self, to: str, message: str) -> None:
        self.sent.append(f"to {to}: {message}")


@dataclass
class FixedClock:
    day: date

    def today(self) -> date:
        return self.day


# --- 4. COMPOSITION ROOT: the only place that chooses implementations ------------------


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        "CREATE TABLE workshops (id INTEGER PRIMARY KEY, title TEXT, capacity INTEGER, starts_on TEXT);"
        "CREATE TABLE bookings (workshop_id INTEGER REFERENCES workshops(id), email TEXT);"
    )


def build_with_sqlite(
    conn: sqlite3.Connection, today: date
) -> tuple[BookSeat, RecordingEmailSender]:
    email = RecordingEmailSender()
    return BookSeat(SqliteWorkshopRepository(conn), email, FixedClock(today)), email


def build_in_memory(
    today: date,
) -> tuple[BookSeat, InMemoryWorkshopRepository, RecordingEmailSender]:
    repo, email = InMemoryWorkshopRepository(), RecordingEmailSender()
    return BookSeat(repo, email, FixedClock(today)), repo, email


def main() -> None:
    today = date(2026, 11, 30)
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    conn.execute("INSERT INTO workshops VALUES (1, 'Intro to Python', 2, '2026-12-10')")
    conn.commit()

    print("— AFTER, with SQLite adapters —")
    book_seat, email = build_with_sqlite(conn, today)
    for person in ("ada@example.com", "lin@example.com", "ada@example.com", "sam@example.com"):
        try:
            book_seat(1, person)
            print(f"  {person:16} booked")
        except BookingRefused as err:
            print(f"  {person:16} refused: {err}")
    print("  emails:", email.sent)

    print("\n— the SAME use case, with in-memory adapters (no database at all) —")
    book_seat, repo, email = build_in_memory(today)
    repo.save(Workshop(1, "Intro to Python", 1, date(2026, 12, 10)))
    book_seat(1, "ada@example.com")
    print("  attendees:", repo.workshops[1].attendees, "| emails:", email.sent)

    print("\n— the domain rule tested on its own: no repository, no email, no clock —")
    workshop = Workshop(2, "Testing", 5, starts_on=date(2026, 12, 1))
    try:
        workshop.book("x@example.com", today=date(2026, 12, 1))
    except BookingRefused as err:
        print("  ", err)

    print("\n— BEFORE: works, but every test needs a real database and today's real date —")
    # It reads the real clock, so a workshop on 2026-12-10 would start failing after that
    # day: a time bomb. Its tests need a date far in the future instead.
    conn.execute(
        "INSERT INTO workshops VALUES (2, 'Intro to Python (far future)', 2, '2099-12-10')"
    )
    print("  ", book_seat_bad(conn, 2, "ada@example.com"), "| sent:", SENT_EMAILS_BAD[-1:])
    conn.close()


if __name__ == "__main__":
    main()
