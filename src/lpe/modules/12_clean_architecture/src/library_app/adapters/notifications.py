"""Small adapters for the ``Notifier`` and ``Clock`` ports.

Real systems would send email or SMS here; the application never knows which.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TextIO

from ..domain import MemberId


@dataclass
class RecordingNotifier:
    """Keeps messages in a list: for tests and demos."""

    sent: list[tuple[str, str]] = field(default_factory=list)

    def notify(self, member_id: MemberId, message: str) -> None:
        self.sent.append((str(member_id), message))


@dataclass
class PrintingNotifier:
    out: TextIO

    def notify(self, member_id: MemberId, message: str) -> None:
        print(f"[to {member_id}] {message}", file=self.out)


class SystemClock:
    def today(self) -> date:
        return date.today()


@dataclass
class FixedClock:
    """Tests and demos control "today" (and move it forward to make loans overdue)."""

    current: date

    def today(self) -> date:
        return self.current
