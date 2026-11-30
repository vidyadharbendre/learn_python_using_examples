"""Tests for module 12_clean_architecture.

The tests mirror the layers, which is one of clean architecture's main benefits:

- **Domain** tests: pure objects, no fakes needed at all.
- **Application** tests: use cases with an in-memory unit of work, a fixed clock, and a
  recording notifier. They run **twice**, against in-memory and SQLite storage, as
  contract tests for the adapters.
- **Adapter** tests: the CLI's exit codes and the SQLite file's persistence.
- **Architecture** tests: the dependency rule itself (lesson 5), so a wrong-way import
  fails CI like any other bug.

The lesson folder is put on ``sys.path`` so ``import library_app`` works here exactly
as it does when you run a lesson script.

Run all:        python -m pytest tests/modules/test_12_clean_architecture.py
Run one lesson: python -m pytest tests/modules/test_12_clean_architecture.py -k enforcing_boundaries
"""

from __future__ import annotations

import importlib
import io
import shutil
import sqlite3
import sys
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "lpe"
    / "modules"
    / "12_clean_architecture"
    / "src"
)
if str(LESSONS_DIR) not in sys.path:
    sys.path.insert(0, str(LESSONS_DIR))  # so `import library_app` works, as in the lessons


def lesson(name: str) -> ModuleType:
    return importlib.import_module(name)  # the lesson names are unique across the repo


layers = lesson("layers_and_dependency_rule")
domain_lesson = lesson("domain_model")
use_cases = lesson("use_cases_and_ports")
composition = lesson("adapters_and_composition")
boundaries = lesson("enforcing_boundaries")
practice = lesson("clean_architecture_in_practice")

domain: Any = importlib.import_module("library_app.domain")
application: Any = importlib.import_module("library_app.application")
bootstrap: Any = importlib.import_module("library_app.bootstrap")
cli: Any = importlib.import_module("library_app.adapters.cli")

DUNE, EMMA, KINDRED = "9780441013593", "9780141439587", "9780807083697"
START = date(2026, 11, 1)


# --- 1. layers and the dependency rule ------------------------------------------------


@pytest.mark.parametrize(
    ("today", "attendees", "email", "reason"),
    [
        (date(2026, 12, 10), [], "a@x", "too late to book"),
        (date(2026, 11, 1), ["a@x"], "a@x", "already booked"),
        (date(2026, 11, 1), ["b@x", "c@x"], "a@x", "full"),
    ],
)
def test_layers_and_dependency_rule_domain_rules_need_no_infrastructure(
    today: date, attendees: list[str], email: str, reason: str
) -> None:
    workshop = layers.Workshop(1, "Python", 2, date(2026, 12, 10), list(attendees))
    with pytest.raises(layers.BookingRefused, match=reason):
        workshop.book(email, today)


def test_layers_and_dependency_rule_use_case_with_in_memory_adapters() -> None:
    book_seat, repo, email = layers.build_in_memory(date(2026, 11, 1))
    repo.save(layers.Workshop(1, "Python", 1, date(2026, 12, 10)))
    book_seat(1, "a@x")
    assert repo.workshops[1].attendees == ["a@x"]
    assert email.sent == ["to a@x: you're booked on Python"]
    with pytest.raises(layers.WorkshopNotFound):
        book_seat(99, "a@x")


def test_layers_and_dependency_rule_same_use_case_on_sqlite() -> None:
    conn = sqlite3.connect(":memory:")
    layers.create_schema(conn)
    conn.execute("INSERT INTO workshops VALUES (1, 'Python', 1, '2026-12-10')")
    book_seat, email = layers.build_with_sqlite(conn, date(2026, 11, 1))
    book_seat(1, "a@x")
    with pytest.raises(layers.BookingRefused, match="full"):
        book_seat(1, "b@x")
    assert conn.execute("SELECT email FROM bookings").fetchall() == [("a@x",)]
    conn.close()


def test_layers_and_dependency_rule_the_ball_of_mud_still_works() -> None:
    conn = sqlite3.connect(":memory:")
    layers.create_schema(conn)
    conn.execute(
        "INSERT INTO workshops VALUES (1, 'Python', 1, '2099-12-10')"
    )  # it reads the REAL clock
    assert layers.book_seat_bad(conn, 1, "a@x") == "ok"
    assert layers.book_seat_bad(conn, 1, "b@x") == "error: full"
    assert layers.book_seat_bad(conn, 2, "a@x") == "error: no such workshop"
    conn.close()


# --- 2. the domain model --------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["978-0-441-01359-3", "9780441013593", "978 0441013593", EMMA, KINDRED]
)
def test_domain_model_valid_isbns_are_normalised(text: str) -> None:
    isbn = domain.Isbn(text)
    assert len(str(isbn)) == 13 and str(isbn).isdigit()


@pytest.mark.parametrize(
    ("text", "message"),
    [("978-0-441-01359-4", "check digit"), ("12345", "13 digits"), ("97804410135X3", "13 digits")],
)
def test_domain_model_invalid_isbns_cannot_exist(text: str, message: str) -> None:
    with pytest.raises(domain.InvalidIsbn, match=message):
        domain.Isbn(text)


def test_domain_model_value_objects_compare_by_value() -> None:
    assert domain.Isbn("978-0-441-01359-3") == domain.Isbn(DUNE)
    assert len({domain.Isbn(DUNE), domain.Isbn("978-0441013593")}) == 1  # hashable
    assert domain.Money(1250) + domain.Money(75) == domain.Money(1325)
    assert str(domain.Money(5)) == "0.05"
    with pytest.raises(domain.DomainError):
        domain.MemberId("  ")


def test_domain_model_book_guards_its_invariants() -> None:
    book = domain.Book(domain.Isbn(DUNE), "Dune", copies_total=2)
    book.check_out()
    book.check_out()
    with pytest.raises(domain.BookUnavailable):
        book.check_out()
    book.check_in()
    assert book.copies_available == 1
    for bad in (
        {"copies_total": 0},
        {"copies_total": 1, "copies_on_loan": 2},
        {"copies_total": 1, "copies_on_loan": -1},
    ):
        with pytest.raises(domain.DomainError):
            domain.Book(domain.Isbn(DUNE), "Dune", **bad)
    with pytest.raises(domain.DomainError):
        domain.Book(domain.Isbn(DUNE), "Dune", 1).check_in()


def test_domain_model_loans_are_immutable_and_follow_renewal_rules() -> None:
    loan = domain.Loan(
        "L1", domain.Isbn(DUNE), domain.MemberId("m1"), START, domain.due_date(START)
    )
    once = loan.renewed(START + timedelta(days=5))
    assert (loan.due_on, once.due_on, once.renewals) == (date(2026, 11, 22), date(2026, 12, 13), 1)
    twice = once.renewed(START + timedelta(days=30))
    with pytest.raises(domain.RenewalNotAllowed, match="already renewed"):
        twice.renewed(START + timedelta(days=40))
    with pytest.raises(domain.RenewalNotAllowed, match="overdue"):
        loan.renewed(date(2026, 11, 23))
    returned = loan.returned(date(2026, 11, 25))
    assert returned.days_late(date(2026, 11, 25)) == 3 and not returned.is_active
    with pytest.raises(domain.DomainError):
        returned.returned(date(2026, 11, 26))
    with pytest.raises(domain.RenewalNotAllowed):
        returned.renewed(date(2026, 11, 20))


def test_domain_model_policy_checks_rules_in_order() -> None:
    ada = domain.Member(domain.MemberId("m1"), "Ada", max_loans=1)
    book = domain.Book(domain.Isbn(KINDRED), "Kindred", 1)
    overdue = domain.Loan("L1", domain.Isbn(EMMA), ada.id, date(2026, 9, 1), date(2026, 9, 22))
    with pytest.raises(
        domain.HasOverdueLoans
    ):  # overdue wins, even though the limit is reached too
        domain.check_can_borrow(ada, [overdue], book, START)
    current = domain.Loan("L2", domain.Isbn(EMMA), ada.id, START, domain.due_date(START))
    with pytest.raises(domain.LoanLimitReached):
        domain.check_can_borrow(ada, [current], book, START)
    same_book = domain.Loan("L3", book.isbn, ada.id, START, domain.due_date(START))
    with pytest.raises(domain.AlreadyBorrowed):
        domain.check_can_borrow(ada, [same_book], book, START)
    book.check_out()
    with pytest.raises(domain.BookUnavailable):
        domain.check_can_borrow(ada, [], book, START)


@pytest.mark.parametrize(("days", "cents"), [(0, 0), (1, 25), (39, 975), (40, 1000), (400, 1000)])
def test_domain_model_late_fee_is_capped(days: int, cents: int) -> None:
    assert domain.late_fee(days) == domain.Money(cents)


# --- 3. use cases and ports (run against BOTH storage adapters) -----------------------


@pytest.fixture(params=["memory", "sqlite"])
def app(request: pytest.FixtureRequest) -> Iterator[Any]:
    built = bootstrap.build(bootstrap.Config(storage=request.param, today=START))
    built.library.register_member("m1", "Ada", max_loans=2)
    built.library.register_member("m2", "Lin")
    built.library.add_book(DUNE, "Dune", copies=1)
    built.library.add_book(EMMA, "Emma", copies=2)
    yield built
    built.close()


def test_use_cases_and_ports_borrow_and_notify(app: Any) -> None:
    receipt = app.library.borrow("m1", DUNE)
    assert (receipt.loan_id, receipt.title, receipt.due_on) == ("L0001", "Dune", date(2026, 11, 22))
    assert app.notifier.sent == [("m1", "You borrowed 'Dune'. Please return it by 2026-11-22.")]
    with pytest.raises(domain.BookUnavailable):
        app.library.borrow("m2", DUNE)


def test_use_cases_and_ports_rules_and_errors(app: Any) -> None:
    app.library.borrow("m1", DUNE)
    app.library.borrow("m1", EMMA)
    with pytest.raises(domain.AlreadyBorrowed):
        app.library.borrow("m1", DUNE)
    with pytest.raises(application.NotFound):
        app.library.borrow("nobody", EMMA)
    with pytest.raises(application.NotFound):
        app.library.return_book("m2", DUNE)
    with pytest.raises(application.AlreadyExists):
        app.library.register_member("m1", "Again")
    with pytest.raises(application.AlreadyExists):
        app.library.add_book(DUNE, "Dune again")
    with pytest.raises(domain.InvalidIsbn):
        app.library.borrow("m1", "123")


def test_use_cases_and_ports_failed_command_changes_nothing(app: Any) -> None:
    app.library.borrow("m1", DUNE)
    with pytest.raises(domain.BookUnavailable):
        app.library.borrow("m2", DUNE)
    summary = app.library.summary("m2")
    assert summary.loans == [] and summary.can_borrow == 3
    assert len(app.notifier.sent) == 1  # nothing published for the refused loan


def test_use_cases_and_ports_return_late_and_renew(app: Any) -> None:
    app.library.borrow("m1", DUNE)
    app.clock.current = START + timedelta(days=10)
    assert app.library.renew("m1", DUNE).due_on == date(2026, 12, 13)
    app.clock.current = date(2026, 12, 17)
    assert app.library.summary("m1").loans[0].overdue
    receipt = app.library.return_book("m1", DUNE)
    assert (receipt.days_late, receipt.fee) == (4, domain.Money(100))
    assert app.notifier.sent[-1] == ("m1", "Thanks for returning 'Dune': 4 day(s) late, fee 1.00.")
    assert app.library.borrow("m2", DUNE).loan_id == "L0002"  # the copy is available again


def test_use_cases_and_ports_overdue_blocks_new_loans(app: Any) -> None:
    app.library.borrow("m1", DUNE)
    app.clock.current = START + timedelta(days=30)
    with pytest.raises(domain.HasOverdueLoans):
        app.library.borrow("m1", EMMA)


def test_use_cases_and_ports_publish_only_after_commit() -> None:
    library, uow, _, notifier = use_cases.build()
    uow.fail_next_commit = True
    with pytest.raises(use_cases.CommitFails):
        library.borrow("m1", DUNE)
    assert notifier.messages == []
    book = uow.books.get(domain.Isbn(DUNE))
    assert book is not None and book.copies_on_loan == 0  # rolled back
    library.borrow("m1", DUNE)  # and it works once the "database" is back
    assert len(notifier.messages) == 1


def test_use_cases_and_ports_queries_do_not_commit() -> None:
    library, uow, _, _ = use_cases.build()
    commits = uow.commits
    library.summary("m1")
    assert uow.commits == commits


# --- 4. adapters and the composition root ---------------------------------------------


def run_cli(db: Path, *argv: str, today: date = START) -> tuple[int, str]:
    built = bootstrap.build(bootstrap.Config(storage="sqlite", db_path=db, today=today))
    out = io.StringIO()
    try:
        return cli.run(list(argv), built.library, out), out.getvalue()
    finally:
        built.close()


def test_adapters_and_composition_cli_exit_codes(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    assert run_cli(db, "add-book", DUNE, "Dune")[0] == 0
    assert run_cli(db, "register", "m1", "Ada")[0] == 0
    assert run_cli(db, "register", "m2", "Lin")[0] == 0
    assert run_cli(db, "borrow", "m1", DUNE) == (
        0,
        "borrow ok: 'Dune' due 2026-11-22 (loan L0001)\n",
    )
    assert run_cli(db, "borrow", "m2", DUNE)[0] == 1  # refused by a rule
    assert run_cli(db, "borrow", "m9", DUNE)[0] == 2  # unknown member
    assert run_cli(db, "borrow", "m1", "123")[0] == 2  # invalid input
    code, output = run_cli(db, "status", "m1")
    assert code == 0 and "'Dune' due 2026-11-22" in output


def test_adapters_and_composition_cli_rejects_bad_arguments(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as excinfo:
        run_cli(tmp_path / "lib.db", "fly-to-the-moon")
    assert excinfo.value.code == 2


def test_adapters_and_composition_sqlite_persists_across_runs(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    run_cli(db, "add-book", DUNE, "Dune", "--copies", "2")
    run_cli(db, "register", "m1", "Ada")
    run_cli(db, "borrow", "m1", DUNE)
    rows = (
        sqlite3.connect(db)
        .execute("SELECT isbn, copies_total, copies_on_loan FROM books")
        .fetchall()
    )
    assert rows == [(DUNE, 2, 1)]
    assert "1 loan(s)" in run_cli(db, "status", "m1")[1]


def test_adapters_and_composition_scenario_is_identical_on_both_adapters() -> None:
    assert composition.scenario("memory") == composition.scenario("sqlite")


def test_adapters_and_composition_config_switches_adapters() -> None:
    out = io.StringIO()
    built = bootstrap.build(bootstrap.Config(today=START, notifications="print", out=out))
    built.library.register_member("m1", "Ada")
    built.library.add_book(DUNE, "Dune")
    built.library.borrow("m1", DUNE)
    assert out.getvalue() == "[to m1] You borrowed 'Dune'. Please return it by 2026-11-22.\n"
    assert type(bootstrap.build().clock).__name__ == "SystemClock"  # no fixed date: the real clock


# --- 5. enforcing boundaries ----------------------------------------------------------


def test_enforcing_boundaries_library_app_follows_the_dependency_rule() -> None:
    assert boundaries.check() == []  # THE architecture test: fails CI on a wrong-way import


def test_enforcing_boundaries_resolves_relative_imports() -> None:
    refs = {(r.module, r.target) for r in boundaries.find_imports(boundaries.PACKAGE_DIR)}
    assert ("library_app.adapters.memory", "library_app.domain") in refs  # from ..domain
    assert ("library_app.application", "library_app.domain") in refs  # from .domain
    assert ("library_app.bootstrap", "library_app.adapters.sqlite") in refs  # from .adapters.sqlite


@pytest.mark.parametrize(
    ("module", "is_package", "level", "name", "expected"),
    [
        ("pkg.a.b", False, 1, "c", "pkg.a.c"),
        ("pkg.a.b", False, 2, "c", "pkg.c"),
        ("pkg.a", True, 1, "c", "pkg.a.c"),  # __init__.py: "." is the package itself
        ("pkg.a.b", False, 1, None, "pkg.a"),  # from . import x
        ("pkg.a", False, 0, "os.path", "os.path"),
    ],
)
def test_enforcing_boundaries_relative_resolution_rules(
    module: str, is_package: bool, level: int, name: str | None, expected: str
) -> None:
    assert boundaries._resolve(module, is_package, level, name) == expected


def test_enforcing_boundaries_detects_violations(tmp_path: Path) -> None:
    broken = tmp_path / "library_app"
    shutil.copytree(boundaries.PACKAGE_DIR, broken, ignore=shutil.ignore_patterns("__pycache__"))
    (broken / "domain.py").write_text(
        (broken / "domain.py").read_text()
        + "\nimport sqlite3\nimport requests\nfrom .application import Library\n"
    )
    (broken / "adapters" / "memory.py").write_text(
        (broken / "adapters" / "memory.py").read_text() + "\nfrom ..bootstrap import build\n"
    )
    found = {(v.ref.module, v.ref.target): v.reason for v in boundaries.check(broken)}
    assert "must not do I/O" in found[("library_app.domain", "sqlite3")]
    assert "only import the standard library" in found[("library_app.domain", "requests")]
    assert (
        "outer layer library_app.application"
        in found[("library_app.domain", "library_app.application")]
    )
    assert (
        "outer layer library_app.bootstrap"
        in found[("library_app.adapters.memory", "library_app.bootstrap")]
    )
    assert len(found) == 4  # and nothing else in the package is flagged


def test_enforcing_boundaries_domain_imports_nothing_internal() -> None:
    graph = boundaries.dependency_graph()
    assert graph["library_app.domain"] == set()
    assert graph["library_app.application"] == {"library_app.domain"}


# --- 6. clean architecture in practice ------------------------------------------------


def test_clean_architecture_in_practice_renewal_end_to_end(tmp_path: Path) -> None:
    transcript = practice.cli_session(tmp_path / "lib.db")
    codes = [code for _, code, _ in transcript]
    assert codes == [0, 0, 0, 0, 0, 1, 0, 1, 0]
    assert "already renewed 2 times" in transcript[5][2]
    assert "OVERDUE" in transcript[6][2]
    assert "late fee 1.75" in transcript[8][2]


@pytest.mark.parametrize("seed", [1, 2, 3, 2026])
def test_clean_architecture_in_practice_adapters_agree_on_random_operations(seed: int) -> None:
    operations = practice.random_operations(seed, count=150)
    assert practice.replay("memory", operations) == practice.replay("sqlite", operations)


def test_clean_architecture_in_practice_runs_as_a_program(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = str(tmp_path / "lib.db")
    assert practice.main(["--db", db, "add-book", DUNE, "Dune"]) == 0
    assert practice.main(["--db", db, "register", "m1", "Ada"]) == 0
    assert practice.main(["--db", db, "borrow", "m1", DUNE]) == 0
    assert practice.main(["--db", db, "borrow", "m1", DUNE]) == 1
    output = capsys.readouterr().out
    assert "[to m1] You borrowed 'Dune'" in output and "refused:" in output


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "module", [layers, domain_lesson, use_cases, composition, boundaries], ids=lambda m: m.__name__
)
def test_lesson_demo_runs(module: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    module.main()
    assert capsys.readouterr().out.strip()


def test_lesson_demo_runs_clean_architecture_in_practice(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert practice.main([]) == 0
    assert "identical results: True" in capsys.readouterr().out
