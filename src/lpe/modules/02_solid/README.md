# 02_solid — The SOLID Design Principles

The third module in the learning path. SOLID is five principles for object-oriented code
that stays easy to change, test, and extend as a project grows. Every lesson shows a
**BEFORE** version (a realistic violation) and an **AFTER** version (the fix) side by side,
so you learn to *recognize* the problem, not just memorize the rule.

## Goals

By the end of this module you should be able to:

- Explain each SOLID principle in one sentence, with an example.
- Spot the code smells that signal a violation (see the table below).
- Refactor a violation into a clean design using classes, Protocols, and composition.
- Use dependency injection and test doubles to unit test without networks, disks, or APIs.
- Judge when a principle is worth applying, and when it would be over-engineering.

## SOLID at a glance

| Letter | Principle | One-sentence version | Smell that signals a violation | Lesson |
|---|---|---|---|---|
| **S** | Single Responsibility | A class should have one reason to change | Class mixes business rules, formatting, I/O, and notifications | 1 |
| **O** | Open/Closed | Add behaviour by adding code, not editing working code | Growing `if/elif` chain on a type string | 2 |
| **L** | Liskov Substitution | A subclass must work anywhere its parent is expected | Subclass overrides a method to `raise NotImplementedError` or quietly changes behaviour | 3 |
| **I** | Interface Segregation | Don't force clients to depend on methods they don't use | Fat interface; implementations full of `NotImplementedError` | 4 |
| **D** | Dependency Inversion | Depend on abstractions; inject the details | `self.client = SmtpClient()` inside business logic; untestable without real services | 5 |

How they connect: **SRP** splits code into focused pieces, **ISP** keeps the interfaces
between those pieces small, **DIP** wires them together through those interfaces, **OCP**
is the payoff (new features plug in), and **LSP** keeps every plug-in trustworthy.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Module 01_oop_foundations** | Inheritance, ABCs, Protocols, composition, and dataclasses are used everywhere here | `src/lpe/modules/01_oop_foundations/README.md` |
| **Python 3.11+** | Matches the project's target | `python3 --version` |
| **Virtual environment + dev tools** | Tests, lint, type checks; **mypy matters in this module** because it verifies Protocols | see one-time setup below |

**The lesson code uses only the standard library** (`abc`, `dataclasses`, `typing`):
nothing extra to install to *run* it.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_02_solid.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering the principle, what
you will learn, how to run and test it, exercises, and links for further reading.

| # | Lesson | BEFORE (violation) | AFTER (fix) |
|---|---|---|---|
| 1 | [`single_responsibility.py`](src/single_responsibility.py) | `InvoiceManagerBad` calculates, formats, saves, and emails | `Invoice`, `InvoiceTextFormatter`, `InvoiceFileStore`, `InvoiceEmailComposer`, coordinated by `InvoiceService` |
| 2 | [`open_closed.py`](src/open_closed.py) | `calculate_discount_bad` with an `if/elif` per customer type | `DiscountPolicy` Protocol + one class per rule + a registry |
| 3 | [`liskov_substitution.py`](src/liskov_substitution.py) | `SquareBad(RectangleBad)`, `PenguinBad(BirdBad)` | Immutable `Rectangle`/`Square` behind `Shape`; `Bird` → `FlyingBird`/`Penguin` |
| 4 | [`interface_segregation.py`](src/interface_segregation.py) | `MultiFunctionDeviceBad` forces printers to "scan" and "fax" | Small `Printer`, `Scanner`, `Fax` Protocols |
| 5 | [`dependency_inversion.py`](src/dependency_inversion.py) | `OrderNotifierBad` creates its own `SmtpClient` | `MessageSender` Protocol, injected senders, `InMemorySender` fake, `build_notifier` composition root |
| 6 | [`solid_in_practice.py`](src/solid_in_practice.py) | Sketch of a typical all-in-one checkout | `CheckoutService` applying all five principles, tested entirely with fakes |

## How to study each lesson

1. **Read** the principle and the BEFORE code first. Before reading on, ask yourself:
   *what will hurt when requirements change?*
2. **Read** the AFTER code and find exactly where the pain went away.
3. **Run** the demo; the output labels BEFORE and AFTER lines:
   ```bash
   python src/lpe/modules/02_solid/src/open_closed.py
   ```
4. **Test** it (each header lists its `-k` filter). Compare how hard it is to test the
   BEFORE vs AFTER classes:
   ```bash
   python -m pytest tests/modules/test_02_solid.py -k open_closed
   ```
5. **Exercise**: do the "Try it yourself" tasks, including the ones that ask you to count
   how many existing lines you had to edit.
6. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): refactor a report generator

Create `src/report_kata.py` and start from this deliberately bad class:

```python
class SalesReport:
    def generate(self, csv_path: str, fmt: str, email_to: str) -> None:
        rows = [line.split(",") for line in open(csv_path)]   # reading
        total = sum(float(r[2]) for r in rows)                # calculating
        if fmt == "text":                                     # formatting (if/elif)
            out = f"Total: {total}"
        elif fmt == "html":
            out = f"<h1>Total: {total}</h1>"
        else:
            raise ValueError(fmt)
        import smtplib                                        # sending (hard-wired)
        smtplib.SMTP("smtp.example.com").sendmail("me", email_to, out)
```

1. **S**: split it into a reader, a calculator, formatters, and a sender.
2. **O**: add a Markdown format without editing existing formatters.
3. **L**: make sure every formatter honours the same contract (input → `str`, no surprises).
4. **I**: the calculator should depend only on "something that yields rows".
5. **D**: inject the reader and sender; test the whole flow with in-memory fakes and
   `tmp_path`, with **no real email sent**.
6. Make ruff and mypy pass.

## Notes and common pitfalls

- **SOLID is guidance, not law.** A 20-line script doesn't need five Protocols. Apply a
  principle when you feel the pain it solves: frequent edits, hard tests, ripple effects.
- **SRP ≠ "one method per class".** It means one *reason to change* (one actor).
- **OCP doesn't forbid editing.** Fixing bugs and improving code is fine; the goal is that
  *adding a variant* doesn't require editing tested code.
- **LSP is about behaviour, not types.** mypy can't catch `SquareBad`; only tests written
  against the parent's contract can.
- **DIP ≠ DI frameworks.** Passing objects into `__init__` is all you need in Python.
- **Protocols vs ABCs:** use a `Protocol` when you don't control the implementing classes or
  want zero coupling; use an ABC when you want shared code or runtime enforcement.
- **Why load-by-path in tests?** The folder name `02_solid` starts with a digit, so it is not
  importable as a package; the tests load each lesson from its file path.

## Further reading

- Robert C. Martin, *Clean Architecture* (2017): chapters 7–11, one per principle
- [SOLID (Wikipedia)](https://en.wikipedia.org/wiki/SOLID): history and links to each principle
- [Real Python: SOLID Principles in Python](https://realpython.com/solid-principles-python/)
- [Refactoring Guru: code smells](https://refactoring.guru/refactoring/smells) and [design patterns](https://refactoring.guru/design-patterns)
- [Martin Fowler: Dependency Injection](https://martinfowler.com/articles/injection.html)
- [PEP 544: Protocols](https://peps.python.org/pep-0544/)
- Next: [`03_testing`](../03_testing/README.md) goes deeper on the fakes and test design used here
