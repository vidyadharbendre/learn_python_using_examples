"""
Lesson 4 — I: Interface Segregation Principle (ISP)
===================================================

Module 02_solid · Lesson 4 of 6 · Previous: liskov_substitution.py · Next: dependency_inversion.py

The principle
-------------
    "Clients should not be forced to depend on methods they do not use."
    — Robert C. Martin

One big "do everything" interface forces simple classes to implement methods they can't
support, usually as ``raise NotImplementedError`` (which also breaks LSP from lesson 3).
Split it into small, focused interfaces; classes implement only what they really do.

What you will learn
-------------------
- The smell: a "fat" abstract base class plus implementations full of
  ``NotImplementedError``.
- Splitting it into small ``Protocol`` interfaces (``Printer``, ``Scanner``, ``Fax``).
- A class may implement several small interfaces; functions ask only for the one they need.
- Combining small protocols into a bigger one when a client really needs several.
- In Python, Protocols make ISP cheap: no inheritance, just matching methods.

Key concepts
------------
fat interfaces · role interfaces · Protocol composition · minimal dependencies

Prerequisites
-------------
- Python 3.11 or newer. Lesson 3 (LSP) and 01_oop_foundations/polymorphism.py.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/interface_segregation.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k interface_segregation

Try it yourself
---------------
1. Add a ``Copier`` protocol (``copy_document``) and a ``PhotoCopier`` class.
2. Change ``print_all`` to accept ``Printer``. Can it still receive an ``OfficeMachine``?
3. Pass a ``SimplePrinter`` to ``archive_documents`` and run ``mypy src``. Read the error.

Further reading
---------------
- Interface segregation principle: https://en.wikipedia.org/wiki/Interface_segregation_principle
- PEP 544, Protocols: https://peps.python.org/pep-0544/
- mypy, combining protocols: https://mypy.readthedocs.io/en/stable/protocols.html
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Protocol

# ======================================================================================
# BEFORE: one fat interface for every device
# ======================================================================================


class MultiFunctionDeviceBad(ABC):
    @abstractmethod
    def print_document(self, doc: str) -> str: ...

    @abstractmethod
    def scan_document(self, doc: str) -> str: ...

    @abstractmethod
    def fax_document(self, doc: str, number: str) -> str: ...


class BasicPrinterBad(MultiFunctionDeviceBad):
    """Can only print, but is FORCED to 'implement' scanning and faxing."""

    def print_document(self, doc: str) -> str:
        return f"printed: {doc}"

    def scan_document(self, doc: str) -> str:
        raise NotImplementedError("this printer cannot scan")

    def fax_document(self, doc: str, number: str) -> str:
        raise NotImplementedError("this printer cannot fax")


# ======================================================================================
# AFTER: small role interfaces
# ======================================================================================


class Printer(Protocol):
    def print_document(self, doc: str) -> str: ...


class Scanner(Protocol):
    def scan_document(self, doc: str) -> str: ...


class Fax(Protocol):
    def fax_document(self, doc: str, number: str) -> str: ...


class PrinterScanner(Printer, Scanner, Protocol):
    """Combine small protocols only where a client genuinely needs both."""


class SimplePrinter:
    """Implements exactly one role. No fake methods."""

    def print_document(self, doc: str) -> str:
        return f"printed: {doc}"


class DeskScanner:
    def scan_document(self, doc: str) -> str:
        return f"scanned: {doc}"


class OfficeMachine:
    """Implements all three roles, because it really can do all three."""

    def print_document(self, doc: str) -> str:
        return f"office printed: {doc}"

    def scan_document(self, doc: str) -> str:
        return f"office scanned: {doc}"

    def fax_document(self, doc: str, number: str) -> str:
        return f"office faxed {doc} to {number}"


# Clients depend only on the role they use:


def print_all(printer: Printer, docs: Iterable[str]) -> list[str]:
    return [printer.print_document(d) for d in docs]


def digitize(scanner: Scanner, docs: Iterable[str]) -> list[str]:
    return [scanner.scan_document(d) for d in docs]


def archive_documents(device: PrinterScanner, docs: Iterable[str]) -> list[str]:
    """Needs both roles: scan to keep a digital copy, print a paper copy."""
    return [f"{device.scan_document(d)} + {device.print_document(d)}" for d in docs]


def main() -> None:
    bad = BasicPrinterBad()
    print("BEFORE", bad.print_document("report"))
    try:
        bad.scan_document("report")
    except NotImplementedError as err:
        print("BEFORE crash:", err)

    print("AFTER ", print_all(SimplePrinter(), ["a.pdf"]))
    print("AFTER ", digitize(DeskScanner(), ["b.pdf"]))
    print("AFTER ", print_all(OfficeMachine(), ["c.pdf"]))  # big device fits small role
    print("AFTER ", archive_documents(OfficeMachine(), ["d.pdf"]))
    print("AFTER ", OfficeMachine().fax_document("e.pdf", "+1-555-0100"))


if __name__ == "__main__":
    main()
