# 12_clean_architecture — Structuring an Application So It Stays Easy to Change

The thirteenth and final module in the learning path. Every earlier module taught a
technique; this one is about **where code goes**, so that an application survives years
of features and changing teams. You'll study and extend `library_app/`, a small but
complete library-lending application built in layers, and you'll make its architecture
**checkable by a test**.

```
   driving adapters                                                     driven adapters
 (CLI, HTTP, tests) ──calls──►  ┌──────────── application ────────────┐ ◄──implements── (SQLite, memory,
                                │  use cases          ports (Protocols) │                  notifier, clock)
                                │  ┌────────────── domain ──────────┐  │
                                │  │ entities, value objects, rules │  │
                                │  └────────────────────────────────┘  │
                                └───────────────────────────────────────┘
          bootstrap.py (composition root) wires adapters to ports — the only place that knows them all
                    The dependency rule: every import points INWARDS.
```

## Goals

By the end of this module you should be able to:

- Explain the **dependency rule** and recognise code that breaks it.
- Separate **domain** (rules), **application** (use cases + ports), **adapters**
  (I/O), and the **composition root** (wiring).
- Model a domain with **value objects**, **entities**, **domain services**, **errors**,
  and **events**, with no framework imports.
- Write **use cases** that load, decide, save in one transaction, and publish after commit.
- Implement **driving** and **driven** adapters, and swap them by configuration.
- Enforce the architecture with an **automated test** that reads the imports.
- Add a feature **inside out**, and judge when this structure is worth its cost.

## Where things live in `library_app/`

| File | Layer | Contains | May import |
|---|---|---|---|
| [`domain.py`](src/library_app/domain.py) | domain | `Isbn`, `Money`, `Book`, `Loan`, `check_can_borrow`, events, errors | standard library only |
| [`application.py`](src/library_app/application.py) | application | `Library` use cases; ports `UnitOfWork`, `Clock`, `Notifier` | `domain` |
| [`adapters/memory.py`](src/library_app/adapters/memory.py), [`adapters/sqlite.py`](src/library_app/adapters/sqlite.py) | adapters (driven) | storage that implements the ports | `application`, `domain` |
| [`adapters/notifications.py`](src/library_app/adapters/notifications.py) | adapters (driven) | notifiers and clocks | `application`, `domain` |
| [`adapters/cli.py`](src/library_app/adapters/cli.py) | adapters (driving) | the command-line interface | `application`, `domain` |
| [`bootstrap.py`](src/library_app/bootstrap.py) | composition root | `Config`, `build()` | everything |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **The whole course, especially 02 and 10** | SOLID's dependency inversion (02), repository and unit of work (10), Protocols (01), fakes (03), CLIs (09) | earlier module READMEs |
| **Python 3.11+** | `typing.Self`, `sys.stdlib_module_names`, `match` | `python3 --version` |

**Nothing to install**: `library_app` and the lessons use only the standard library.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_12_clean_architecture.py   # should end with "passed"
```

> **Why is `library_app` a package inside `src/`?** The module folder's name starts with a
> digit, so it can't be imported. `library_app/` is a normal package next to the lesson
> files; a lesson script finds it because Python puts the script's own folder on
> `sys.path`, and the tests add that folder explicitly.

## Lessons

Lesson 1 is self-contained. Lessons 2–6 are guided tours of `library_app/`: open the
package file next to the lesson.

| # | Lesson | Tours | Key ideas |
|---|---|---|---|
| 1 | [`layers_and_dependency_rule.py`](src/layers_and_dependency_rule.py) | (a workshop-booking example) | a "ball of mud" vs the same feature in layers; ports; composition root |
| 2 | [`domain_model.py`](src/domain_model.py) | `domain.py` | value objects that can't be invalid, entities with invariants, a domain service, events |
| 3 | [`use_cases_and_ports.py`](src/use_cases_and_ports.py) | `application.py` | load → decide → save → publish; ports owned by the application; publish after commit; CQS |
| 4 | [`adapters_and_composition.py`](src/adapters_and_composition.py) | `adapters/`, `bootstrap.py` | driving vs driven adapters, row ↔ object mapping, exit codes, swapping by config |
| 5 | [`enforcing_boundaries.py`](src/enforcing_boundaries.py) | the whole package | an `ast`-based import checker: the dependency rule as a test |
| 6 | [`clean_architecture_in_practice.py`](src/clean_architecture_in_practice.py) | all of it | "renew a loan" through every layer, end-to-end CLI, randomised adapter contract tests |

## How to study each lesson

1. **Open two files**: the lesson and the `library_app` file it tours. Read the header,
   then the package code, then run the demo:
   ```bash
   python src/lpe/modules/12_clean_architecture/src/use_cases_and_ports.py
   ```
2. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_12_clean_architecture.py -k use_cases_and_ports -v
   ```
3. **Use the application for real**:
   ```bash
   P=src/lpe/modules/12_clean_architecture/src/clean_architecture_in_practice.py
   python $P --db /tmp/library.db add-book 9780441013593 Dune --copies 2
   python $P --db /tmp/library.db register m1 Ada
   python $P --db /tmp/library.db borrow m1 9780441013593
   python $P --db /tmp/library.db status m1
   ```
4. **Break the architecture**: add `import sqlite3` to `domain.py` and run
   `pytest -k library_app_follows`. Then undo it.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): add holds (reservations)

When every copy of a book is out, members can **place a hold**; when a copy comes back, the
first member waiting is notified and the copy is kept for them for 3 days.

1. **Domain**: a `Hold` entity and rules (one hold per member per book; can't hold a book
   you already have; holds expire). Pure tests first.
2. **Application**: `place_hold`, and a change to `return_book` that notifies the next
   member. Which new port method does it need?
3. **Adapters**: a `holds` table in SQLite, the same in memory, and `hold` / `holds` CLI
   commands. Extend the contract tests.
4. **Architecture**: the boundary test must still pass. Add a rule that `adapters.cli`
   never imports `adapters.sqlite`.
5. Write down which files you changed, in which order. Did the inside-out order help?

## Notes and common pitfalls

- **The dependency rule is about imports.** An inner layer must not *import* an outer one,
  even "just for a type hint". Define a Protocol (a port) instead.
- **Ports belong to the layer that uses them.** The application defines `Notifier`; the
  email adapter implements it.
- **Don't let the domain become anemic.** If every rule is in the use cases and the
  domain is just dataclasses, the layering buys little. Rules go in the domain.
- **Map at the boundary.** Adapters convert rows, JSON, and argv into domain objects and
  back; nothing inside sees a `sqlite3.Row` or an HTTP request.
- **Publish events after the commit**, or you'll notify people about things that rolled back.
- **One composition root.** If adapters are created in several places, swapping them
  stops being a one-line change.
- **Make the architecture a test.** Rules that only live in a wiki get broken.
- **Don't over-apply it.** For a one-off script or a tiny CRUD app, this is ceremony. The
  structure pays off when many people change the same code for a long time.

## Further reading

- [Robert C. Martin: The Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html), and the book *Clean Architecture* (2017)
- [Alistair Cockburn: Hexagonal Architecture](https://alistair.cockburn.us/hexagonal-architecture/)
- Percival & Gregory: [*Architecture Patterns with Python*](https://www.cosmicpython.com/) (free online)
- Eric Evans: *Domain-Driven Design* (2003); Vaughn Vernon: *Domain-Driven Design Distilled* (2016)
- [Mark Seemann: Composition Root](https://blog.ploeh.dk/2011/07/28/CompositionRoot/)
- [import-linter](https://import-linter.readthedocs.io/en/stable/): layer contracts as configuration

## You've finished the course

Thirteen modules: from variables and control flow to a layered, tested, observable
application. Good next steps:

- Do the **module exercises** you skipped; they're where the learning sticks.
- Combine modules into a **capstone**: the orders service (08) with storage (10),
  observability (11), and clean layers (12).
- Read other people's code with these lenses: where are the rules, the ports, the adapters?
