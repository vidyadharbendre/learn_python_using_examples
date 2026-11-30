"""
Lesson 2 — Repository and Unit of Work: Storage Behind an Interface
===================================================================

Module 10_storage_caching · Lesson 2 of 6 · Previous: sqlite_essentials.py · Next: schema_migrations.py

When business code is full of SQL, three things go wrong: the rules (like "you can't
overdraw an account") are hard to see among the queries, every test needs a database,
and changing databases means rewriting everything. Two patterns fix this:

- A **Repository** looks like a collection of domain objects (``accounts.get(id)``,
  ``accounts.update(account)``) and hides *how* they are stored.
- A **Unit of Work** groups several repository changes into one **atomic** operation
  and decides, in one place, whether to **commit** or **roll back**.

A money transfer touches two accounts and writes a ledger entry. Either all three
happen, or none do. The ``transfer`` service below contains only business rules; it
runs unchanged on SQLite *and* on an in-memory implementation (for fast tests).

What you will learn
-------------------
- Repository and Unit of Work **Protocols** (02_solid: depend on abstractions).
- ``SqliteUnitOfWork``: repositories sharing one connection and one transaction.
- ``InMemoryUnitOfWork``: the same behaviour with dicts, including **rollback**.
- An explicit ``uow.commit()``: leaving the ``with`` block without it rolls back, so a
  forgotten commit loses changes visibly rather than saving half-finished work.
- **Optimistic concurrency**: a ``version`` column, and ``UPDATE ... WHERE version = ?``
  that detects when someone else changed the row first (the "lost update" problem).
- **Contract tests**: one test suite, run against *both* implementations, which proves
  the fake really behaves like the real thing (see the test file).

Key concepts
------------
repository · unit of work · atomicity · dependency inversion · fake vs real ·
contract tests · optimistic locking · lost update · domain errors

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 02_solid/dependency_inversion.py. 03_testing (fakes).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/repository_and_unit_of_work.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k repository_and_unit_of_work

Try it yourself
---------------
1. Add a ``daily_limit_cents`` to ``Account`` and make ``transfer`` refuse transfers that
   would exceed it. Did you need to touch any SQL? (You'll need one column.)
2. Delete the ``version`` check in ``SqliteAccountRepository.update`` and run the
   ``lost_update`` test. What happens to the money?
3. Write a ``JsonFileUnitOfWork`` that stores everything in one JSON file (use
   ``atomic_write_text`` from module 09). Run the contract tests against it.

Further reading
---------------
- Martin Fowler, "Repository":   https://martinfowler.com/eaaCatalog/repository.html
- Martin Fowler, "Unit of Work": https://martinfowler.com/eaaCatalog/unitOfWork.html
- Percival & Gregory, *Architecture Patterns with Python*, chapters 2 and 6 (free online):
  https://www.cosmicpython.com/book/chapter_06_uow.html
- Optimistic concurrency control: https://en.wikipedia.org/wiki/Optimistic_concurrency_control
"""

from __future__ import annotations

import copy
import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from types import TracebackType
from typing import Protocol, Self

# ======================================================================================
# Domain: plain objects and rules, no storage code at all
# ======================================================================================


@dataclass(frozen=True)
class Account:
    id: str
    owner: str
    balance_cents: int
    version: int = 1  # increases on every update; used to detect concurrent changes


@dataclass(frozen=True)
class LedgerEntry:
    from_account: str
    to_account: str
    amount_cents: int
    at: str


class DomainError(Exception):
    pass


class AccountNotFound(DomainError):
    pass


class InsufficientFunds(DomainError):
    pass


class ConcurrentModification(DomainError):
    """Someone else updated this row after we read it. Reload and try again."""


# ======================================================================================
# Abstractions
# ======================================================================================


class AccountRepository(Protocol):
    def get(self, account_id: str) -> Account: ...
    def add(self, account: Account) -> None: ...
    def update(self, account: Account) -> Account: ...


class LedgerRepository(Protocol):
    def add(self, entry: LedgerEntry) -> None: ...
    def for_account(self, account_id: str) -> list[LedgerEntry]: ...


class UnitOfWork(Protocol):
    accounts: AccountRepository
    ledger: LedgerRepository

    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


# ======================================================================================
# The service: business rules only. It works with ANY UnitOfWork.
# ======================================================================================


def transfer(uow: UnitOfWork, from_id: str, to_id: str, amount_cents: int) -> None:
    if amount_cents <= 0:
        raise DomainError("amount must be positive")
    if from_id == to_id:
        raise DomainError("cannot transfer to the same account")
    with uow:
        source = uow.accounts.get(from_id)
        target = uow.accounts.get(to_id)
        if source.balance_cents < amount_cents:
            raise InsufficientFunds(f"{from_id} has {source.balance_cents}, needs {amount_cents}")
        uow.accounts.update(replace(source, balance_cents=source.balance_cents - amount_cents))
        uow.accounts.update(replace(target, balance_cents=target.balance_cents + amount_cents))
        uow.ledger.add(
            LedgerEntry(
                from_id, to_id, amount_cents, datetime.now(UTC).isoformat(timespec="seconds")
            )
        )
        uow.commit()  # explicit: without this line, __exit__ rolls everything back


def open_account(uow: UnitOfWork, account_id: str, owner: str, deposit_cents: int = 0) -> None:
    with uow:
        uow.accounts.add(Account(account_id, owner, deposit_cents))
        uow.commit()


# ======================================================================================
# SQLite implementation
# ======================================================================================

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id            TEXT PRIMARY KEY,
    owner         TEXT NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0),
    version       INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger (
    id           INTEGER PRIMARY KEY,
    from_account TEXT NOT NULL REFERENCES accounts(id),
    to_account   TEXT NOT NULL REFERENCES accounts(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    at           TEXT NOT NULL
);
"""


class SqliteAccountRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, account_id: str) -> Account:
        row = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise AccountNotFound(account_id)
        return Account(row["id"], row["owner"], row["balance_cents"], row["version"])

    def add(self, account: Account) -> None:
        try:
            self._conn.execute(
                "INSERT INTO accounts VALUES (?, ?, ?, ?)",
                (account.id, account.owner, account.balance_cents, account.version),
            )
        except sqlite3.IntegrityError as err:  # translate storage errors into domain errors
            raise DomainError(f"cannot add account {account.id!r}: {err}") from err

    def update(self, account: Account) -> Account:
        cursor = self._conn.execute(
            "UPDATE accounts SET owner = ?, balance_cents = ?, version = version + 1 WHERE id = ? AND version = ?",
            (account.owner, account.balance_cents, account.id, account.version),
        )
        if cursor.rowcount == 0:  # the version we read is no longer the current one
            raise ConcurrentModification(f"account {account.id!r} was changed by someone else")
        return replace(account, version=account.version + 1)


class SqliteLedgerRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, entry: LedgerEntry) -> None:
        self._conn.execute(
            "INSERT INTO ledger (from_account, to_account, amount_cents, at) VALUES (?, ?, ?, ?)",
            (entry.from_account, entry.to_account, entry.amount_cents, entry.at),
        )

    def for_account(self, account_id: str) -> list[LedgerEntry]:
        rows = self._conn.execute(
            "SELECT * FROM ledger WHERE ? IN (from_account, to_account) ORDER BY id", (account_id,)
        ).fetchall()
        return [
            LedgerEntry(r["from_account"], r["to_account"], r["amount_cents"], r["at"])
            for r in rows
        ]


class SqliteUnitOfWork:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self.accounts: AccountRepository = SqliteAccountRepository(conn)
        self.ledger: LedgerRepository = SqliteLedgerRepository(conn)
        self._committed = False

    @classmethod
    def create(cls, path: str = ":memory:") -> SqliteUnitOfWork:
        conn = sqlite3.connect(path, isolation_level=None)  # explicit transactions (lesson 1)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        return cls(conn)

    def __enter__(self) -> Self:
        self._conn.execute("BEGIN")
        self._committed = False
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._committed:
            self.rollback()  # an exception, or a forgotten commit(): nothing is saved

    def commit(self) -> None:
        self._conn.execute("COMMIT")
        self._committed = True

    def rollback(self) -> None:
        if self._conn.in_transaction:
            self._conn.execute("ROLLBACK")

    def close(self) -> None:
        self._conn.close()


# ======================================================================================
# In-memory implementation: same behaviour, dicts instead of tables
# ======================================================================================


class InMemoryAccountRepository:
    def __init__(self, store: dict[str, Account]) -> None:
        self._store = store

    def get(self, account_id: str) -> Account:
        if account_id not in self._store:
            raise AccountNotFound(account_id)
        return self._store[account_id]

    def add(self, account: Account) -> None:
        if account.id in self._store:
            raise DomainError(f"cannot add account {account.id!r}: already exists")
        if account.balance_cents < 0:
            raise DomainError("balance cannot be negative")  # mirror the CHECK constraint
        self._store[account.id] = account

    def update(self, account: Account) -> Account:
        current = self._store.get(account.id)
        if current is None or current.version != account.version:
            raise ConcurrentModification(f"account {account.id!r} was changed by someone else")
        if account.balance_cents < 0:
            raise DomainError("balance cannot be negative")
        saved = replace(account, version=account.version + 1)
        self._store[account.id] = saved
        return saved


class InMemoryLedgerRepository:
    def __init__(self, entries: list[LedgerEntry]) -> None:
        self._entries = entries

    def add(self, entry: LedgerEntry) -> None:
        self._entries.append(entry)

    def for_account(self, account_id: str) -> list[LedgerEntry]:
        return [e for e in self._entries if account_id in (e.from_account, e.to_account)]


class InMemoryUnitOfWork:
    """Works on a COPY of the data during the block; commit() publishes the copy."""

    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._ledger: list[LedgerEntry] = []
        self._working: tuple[dict[str, Account], list[LedgerEntry]] | None = None
        self.accounts: AccountRepository = InMemoryAccountRepository(self._accounts)
        self.ledger: LedgerRepository = InMemoryLedgerRepository(self._ledger)

    def __enter__(self) -> Self:
        self._working = (copy.copy(self._accounts), list(self._ledger))
        self.accounts = InMemoryAccountRepository(self._working[0])
        self.ledger = InMemoryLedgerRepository(self._working[1])
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.rollback()  # after commit() there's nothing left to discard

    def commit(self) -> None:
        assert self._working is not None, "commit() outside of `with uow:`"
        self._accounts.clear()
        self._accounts.update(self._working[0])
        self._ledger[:] = self._working[1]
        self._working = None

    def rollback(self) -> None:
        self._working = None
        self.accounts = InMemoryAccountRepository(self._accounts)  # reads see committed data
        self.ledger = InMemoryLedgerRepository(self._ledger)


def balances(uow: UnitOfWork, *account_ids: str) -> dict[str, int]:
    return {account_id: uow.accounts.get(account_id).balance_cents for account_id in account_ids}


def main() -> None:
    for label, uow in (("SQLite", SqliteUnitOfWork.create()), ("in-memory", InMemoryUnitOfWork())):
        print(f"— {label} —")
        open_account(uow, "alice", "Alice", 100_00)
        open_account(uow, "bob", "Bob", 20_00)
        transfer(uow, "alice", "bob", 30_00)
        print("  after transfer of 30.00:", balances(uow, "alice", "bob"))
        for attempt in (("bob", "alice", 999_00), ("alice", "carol", 1_00)):
            try:
                transfer(uow, *attempt)
            except DomainError as err:
                print(f"  {type(err).__name__}: {err}")
        print("  unchanged after failures:", balances(uow, "alice", "bob"))
        print(
            "  ledger for bob:",
            [(e.from_account, e.to_account, e.amount_cents) for e in uow.ledger.for_account("bob")],
        )

        with uow:  # forgot to commit: rolled back
            uow.accounts.update(replace(uow.accounts.get("bob"), balance_cents=1_000_000_00))
        print("  after a block without commit():", balances(uow, "bob"))

        stale = uow.accounts.get("alice")  # two requests read the same version...
        transfer(uow, "alice", "bob", 10_00)  # ...one of them saves first
        with uow:
            try:
                uow.accounts.update(replace(stale, balance_cents=stale.balance_cents + 5_00))
            except ConcurrentModification as err:
                print(f"  lost update prevented: {err}")
        print("  final:", balances(uow, "alice", "bob"))
        if isinstance(uow, SqliteUnitOfWork):
            uow.close()  # Python 3.13+ warns about sqlite connections that are never closed


if __name__ == "__main__":
    main()
