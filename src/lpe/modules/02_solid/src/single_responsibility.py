"""
Lesson 1 — S: Single Responsibility Principle (SRP)
===================================================

Module 02_solid · Lesson 1 of 6 · Next: open_closed.py

The principle
-------------
    "A class should have one, and only one, reason to change."  — Robert C. Martin

"Reason to change" means *who* asks for changes. If the finance team (tax rules), the
design team (invoice layout), and the ops team (where files are stored) all edit the same
class, a change for one can break the others. Give each concern its own class.

What you will learn
-------------------
- How to spot an SRP violation: a class whose methods serve different "actors"
  (calculation, presentation, persistence, notification).
- Splitting it into focused classes, each easy to read, test, and change alone.
- Recombining them with a small **service** class that only coordinates the others.
- That SRP is about cohesion, not about "one method per class".

Key concepts
------------
cohesion · separation of concerns · actors · orchestration · testability

Prerequisites
-------------
- Python 3.11 or newer. Module 01_oop_foundations (especially composition and dataclasses).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/single_responsibility.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k single_responsibility

Try it yourself
---------------
1. Add an ``InvoiceHtmlFormatter``. Which classes did you have to change? (Only the service
   wiring, never ``Invoice``.)
2. In ``InvoiceManagerBad``, list every reason it might need to change. Who asks for each?
3. Write a test for ``InvoiceTextFormatter`` that needs no files at all.

Further reading
---------------
- Robert C. Martin, "The Single Responsibility Principle":
  https://blog.cleancoder.com/uncle-bob/2014/05/08/SingleReponsibilityPrinciple.html
- SOLID overview: https://en.wikipedia.org/wiki/SOLID
- Real Python, SOLID principles in Python: https://realpython.com/solid-principles-python/
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

TAX_RATE = 0.18

# ======================================================================================
# BEFORE: one class with four reasons to change
# ======================================================================================


class InvoiceManagerBad:
    """Calculates, formats, saves, AND emails. Four actors share one class."""

    def __init__(self, invoice_id: str, items: list[tuple[str, float, int]]) -> None:
        self.invoice_id = invoice_id
        self.items = items

    def total(self) -> float:  # finance team: tax rules
        subtotal = sum(price * qty for _, price, qty in self.items)
        return round(subtotal * (1 + TAX_RATE), 2)

    def render(self) -> str:  # design team: layout
        lines = [f"INVOICE {self.invoice_id}"]
        lines += [f"{name} x{qty} @ {price:.2f}" for name, price, qty in self.items]
        lines.append(f"TOTAL {self.total():.2f}")
        return "\n".join(lines)

    def save(self, directory: Path) -> Path:  # ops team: storage
        path = directory / f"{self.invoice_id}.txt"
        path.write_text(self.render(), encoding="utf-8")
        return path

    def email(self, to: str) -> str:  # support team: notifications
        return f"To: {to}\nSubject: Invoice {self.invoice_id}\n\n{self.render()}"


# ======================================================================================
# AFTER: one responsibility per class
# ======================================================================================


@dataclass(frozen=True)
class LineItem:
    name: str
    unit_price: float
    quantity: int = 1


@dataclass
class Invoice:
    """Domain data + business rules only. Knows nothing about text, files, or email."""

    invoice_id: str
    items: list[LineItem] = field(default_factory=list)
    tax_rate: float = TAX_RATE

    @property
    def subtotal(self) -> float:
        return round(sum(i.unit_price * i.quantity for i in self.items), 2)

    @property
    def tax(self) -> float:
        return round(self.subtotal * self.tax_rate, 2)

    @property
    def total(self) -> float:
        return round(self.subtotal + self.tax, 2)


class InvoiceTextFormatter:
    """Presentation only. Changes when the layout changes."""

    def render(self, invoice: Invoice) -> str:
        lines = [f"INVOICE {invoice.invoice_id}"]
        lines += [f"{i.name} x{i.quantity} @ {i.unit_price:.2f}" for i in invoice.items]
        lines += [
            f"SUBTOTAL {invoice.subtotal:.2f}",
            f"TAX {invoice.tax:.2f}",
            f"TOTAL {invoice.total:.2f}",
        ]
        return "\n".join(lines)


class InvoiceFileStore:
    """Persistence only. Changes when storage changes (folder, S3, database…)."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def save(self, invoice_id: str, content: str) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{invoice_id}.txt"
        path.write_text(content, encoding="utf-8")
        return path


class InvoiceEmailComposer:
    """Notification only. Changes when email wording changes."""

    def compose(self, invoice: Invoice, body: str, to: str) -> str:
        return f"To: {to}\nSubject: Invoice {invoice.invoice_id}\n\n{body}"


class InvoiceService:
    """Coordinates the parts. Contains no business rules, formatting, or I/O of its own."""

    def __init__(
        self,
        formatter: InvoiceTextFormatter,
        store: InvoiceFileStore,
        composer: InvoiceEmailComposer,
    ) -> None:
        self.formatter = formatter
        self.store = store
        self.composer = composer

    def issue(self, invoice: Invoice, customer_email: str) -> tuple[Path, str]:
        text = self.formatter.render(invoice)
        path = self.store.save(invoice.invoice_id, text)
        email = self.composer.compose(invoice, text, customer_email)
        return path, email


def main() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        bad = InvoiceManagerBad("INV-1", [("Book", 10.0, 2), ("Pen", 1.5, 4)])
        print("BEFORE total:", bad.total(), "| saved to", bad.save(Path(tmp)).name)

        invoice = Invoice("INV-2", [LineItem("Book", 10.0, 2), LineItem("Pen", 1.5, 4)])
        service = InvoiceService(
            InvoiceTextFormatter(), InvoiceFileStore(Path(tmp)), InvoiceEmailComposer()
        )
        path, email = service.issue(invoice, "ada@example.com")
        print("AFTER  total:", invoice.total, "| saved to", path.name)
        print("-" * 30)
        print(email)


if __name__ == "__main__":
    main()
