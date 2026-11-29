"""Lesson 1 tests — pytest basics.

Code under test: src/lpe/modules/03_testing/src/pytest_basics.py

What this file demonstrates, top to bottom:
1. A plain ``assert`` test written in Arrange / Act / Assert form.
2. Grouping related tests in a ``Test*`` class (no ``__init__``, no inheritance needed).
3. ``pytest.raises`` with ``match=`` and inspecting the caught exception.
4. ``pytest.approx`` for floats.
5. Test names that read like a specification: ``test_<unit>_<behaviour>``.

Run:  python -m pytest tests/modules/03_testing/test_pytest_basics.py -v
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

LESSON = Path(__file__).resolve().parents[3] / "src/lpe/modules/03_testing/src/pytest_basics.py"


def load(path: Path) -> ModuleType:
    """Load a lesson by file path (its folder name starts with a digit, so no import)."""
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


basics = load(LESSON)


# --- 1. A plain assert, in Arrange / Act / Assert form --------------------------------


def test_apply_discount_takes_percentage_off() -> None:
    # Arrange: set up the inputs
    price, percent = 80.0, 25.0
    # Act: call the ONE thing being tested
    result = basics.apply_discount(price, percent)
    # Assert: check the outcome
    assert result == 60.0


def test_apply_discount_rounds_to_cents() -> None:
    assert basics.apply_discount(9.99, 33) == 6.69  # 6.6933 -> 6.69


def test_apply_discount_edge_cases() -> None:
    assert basics.apply_discount(50, 0) == 50  # no discount
    assert basics.apply_discount(50, 100) == 0  # everything off


# --- 2. Grouping tests in a class ------------------------------------------------------


class TestParseMoney:
    """Tests for one unit can live together. pytest creates a fresh instance per test."""

    def test_plain_number(self) -> None:
        assert basics.parse_money("12") == 12.0

    def test_dollar_sign_and_thousands_separator(self) -> None:
        assert basics.parse_money("$1,234.50") == 1234.5

    def test_surrounding_whitespace_is_ignored(self) -> None:
        assert basics.parse_money("  7.25 ") == 7.25

    def test_rejects_garbage(self) -> None:
        with pytest.raises(ValueError, match="not a money amount"):
            basics.parse_money("twelve")

    def test_rejects_badly_placed_commas(self) -> None:
        with pytest.raises(ValueError):
            basics.parse_money("1,23,4")


# --- 3. Testing exceptions -------------------------------------------------------------


def test_apply_discount_rejects_negative_price() -> None:
    # `match` is a regex searched in str(error): it proves you got the RIGHT ValueError
    with pytest.raises(ValueError, match="cannot be negative"):
        basics.apply_discount(-1, 10)


def test_apply_discount_error_message_includes_bad_value() -> None:
    with pytest.raises(ValueError) as excinfo:  # keep the exception to inspect it
        basics.apply_discount(10, 150)
    assert "150" in str(excinfo.value)
    assert excinfo.type is ValueError


def test_average_of_empty_sequence_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        basics.average([])


# --- 4. Floats: use pytest.approx ------------------------------------------------------


def test_float_arithmetic_is_not_exact() -> None:
    total = 0.1 + 0.2
    assert total != 0.3  # surprising but true: total is 0.30000000000000004
    assert total == pytest.approx(0.3)  # what you actually mean: "equal within tolerance"


def test_average_with_approx() -> None:
    assert basics.average([0.1, 0.2, 0.3]) == pytest.approx(0.2)


def test_approx_works_on_lists_and_tolerances() -> None:
    sums = [0.1 + 0.2, 0.2 + 0.4]
    assert sums == pytest.approx([0.3, 0.6])  # works element by element
    assert basics.average([99, 101, 100.5]) == pytest.approx(100, abs=0.2)


# --- 5. One behaviour per test, names that read like a spec ----------------------------


def test_split_bill_shares_add_up_to_total() -> None:
    shares = basics.split_bill(10.00, 3)
    assert sum(shares) == pytest.approx(10.00)


def test_split_bill_gives_leftover_cents_to_first_people() -> None:
    assert basics.split_bill(10.00, 3) == [3.34, 3.33, 3.33]


def test_split_bill_single_person_pays_everything() -> None:
    assert basics.split_bill(42.5, 1) == [42.5]


def test_split_bill_needs_at_least_one_person() -> None:
    with pytest.raises(ValueError, match="at least one"):
        basics.split_bill(10, 0)


def test_pytest_basics_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    basics.main()
    assert "split_bill" in capsys.readouterr().out
