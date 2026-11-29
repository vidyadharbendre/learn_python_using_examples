"""Lesson 6 tests — TDD and coverage.

Code under test: src/lpe/modules/03_testing/src/tdd_and_coverage.py

The tests are in the ORDER they were written during the TDD session described in the
lesson's header. Read them top to bottom as the story of how the code grew.

Run:       python -m pytest tests/modules/03_testing/test_tdd_and_coverage.py -v
Coverage:  python -m pytest tests/modules/03_testing \\
               --cov=src/lpe/modules/03_testing/src --cov-branch --cov-report=term-missing
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

LESSON = Path(__file__).resolve().parents[3] / "src/lpe/modules/03_testing/src/tdd_and_coverage.py"


def load(path: Path) -> ModuleType:
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


roman = load(LESSON)


# --- to_roman, grown one test at a time -------------------------------------------------


def test_step1_one_is_I() -> None:
    assert roman.to_roman(1) == "I"


def test_step2_repeats_I() -> None:
    assert roman.to_roman(3) == "III"


@pytest.mark.parametrize(("number", "expected"), [(5, "V"), (10, "X"), (6, "VI"), (20, "XX")])
def test_step3_V_and_X(number: int, expected: str) -> None:
    assert roman.to_roman(number) == expected


@pytest.mark.parametrize(("number", "expected"), [(4, "IV"), (9, "IX"), (14, "XIV"), (40, "XL")])
def test_step4_subtractive_forms(number: int, expected: str) -> None:
    assert roman.to_roman(number) == expected


@pytest.mark.parametrize(
    ("number", "expected"),
    [(1994, "MCMXCIV"), (2026, "MMXXVI"), (444, "CDXLIV"), (3999, "MMMCMXCIX")],
)
def test_step5_big_numbers(number: int, expected: str) -> None:
    assert roman.to_roman(number) == expected


@pytest.mark.parametrize("number", [0, -1, 4000])
def test_step6_out_of_range(number: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 3999"):
        roman.to_roman(number)


@pytest.mark.parametrize("value", [1.0, "5", True])
def test_step6_wrong_type(value: object) -> None:
    with pytest.raises(TypeError):
        roman.to_roman(value)  # True is an int subclass, but it's still rejected


# --- from_roman ---------------------------------------------------------------------------


@pytest.mark.parametrize(("numeral", "expected"), [("XIV", 14), ("MCMXCIV", 1994), ("I", 1)])
def test_step7_from_roman(numeral: str, expected: int) -> None:
    assert roman.from_roman(numeral) == expected


@pytest.mark.parametrize("numeral", ["IIII", "VX", "IC", "XZ", "", "MMMM", "xiv"])
def test_step8_rejects_invalid_numerals(numeral: str) -> None:
    with pytest.raises(ValueError):
        roman.from_roman(numeral)


def test_step8_error_suggests_canonical_form() -> None:
    with pytest.raises(ValueError, match="did you mean IV"):
        roman.from_roman("IIII")


# --- Safety net: the input space is small, so check ALL of it ---------------------------


def test_step9_round_trip_for_every_number() -> None:
    failures = [n for n in range(1, 4000) if roman.from_roman(roman.to_roman(n)) != n]
    assert failures == []


def test_tdd_and_coverage_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    roman.main()
    out = capsys.readouterr().out
    assert "1994 -> MCMXCIV" in out
    assert "did you mean IV" in out
