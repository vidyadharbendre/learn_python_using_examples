"""The composition root: the ONE place that knows which adapter implements which port.

Everything else receives its dependencies. To switch from in-memory storage to SQLite,
or from printed notifications to email, you change a config value here, not the code
that uses them.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, TextIO

from .adapters.memory import InMemoryUnitOfWork
from .adapters.notifications import FixedClock, PrintingNotifier, RecordingNotifier, SystemClock
from .adapters.sqlite import SqliteUnitOfWork
from .application import Clock, Library, Notifier, UnitOfWork


@dataclass(frozen=True)
class Config:
    storage: Literal["memory", "sqlite"] = "memory"
    db_path: Path | None = None  # for "sqlite"; None means an in-memory SQLite database
    today: date | None = None  # fixed date (tests, demos); None means the real date
    notifications: Literal["print", "record"] = "record"
    out: TextIO = field(default=sys.stdout, compare=False)


@dataclass
class App:
    """The wired-up application, plus handles that demos and tests may want to inspect."""

    library: Library
    uow: UnitOfWork
    clock: Clock
    notifier: Notifier

    def close(self) -> None:
        if isinstance(self.uow, SqliteUnitOfWork):
            self.uow.close()


def build(config: Config | None = None) -> App:
    config = config or Config()
    uow: UnitOfWork
    if config.storage == "sqlite":
        uow = SqliteUnitOfWork(config.db_path or ":memory:")
    else:
        uow = InMemoryUnitOfWork()
    clock: Clock = FixedClock(config.today) if config.today else SystemClock()
    notifier: Notifier = (
        PrintingNotifier(config.out) if config.notifications == "print" else RecordingNotifier()
    )
    return App(Library(uow, clock, notifier), uow, clock, notifier)
