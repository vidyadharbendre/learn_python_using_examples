"""Lesson 3 tests — parametrize and markers.

Code under test: src/lpe/modules/03_testing/src/parametrize_and_markers.py

What this file demonstrates, top to bottom:
1. Single-argument parametrize (a table of inputs).
2. Multi-argument parametrize with readable ``ids``, built from boundary values.
3. Stacked parametrize: every combination of two tables.
4. ``pytest.param`` with a strict ``xfail`` to document a known limitation.
5. ``skipif`` (decorator) and ``pytest.importorskip`` (inline) for an optional dependency.
6. A custom ``slow`` marker (registered in pyproject.toml).

Run:  python -m pytest tests/modules/03_testing/test_parametrize_and_markers.py -v -rxs
"""

from __future__ import annotations

import calendar
import importlib.util
import sys
from importlib import metadata
from pathlib import Path
from types import ModuleType

import pytest

LESSON = (
    Path(__file__).resolve().parents[3]
    / "src/lpe/modules/03_testing/src/parametrize_and_markers.py"
)


def load(path: Path) -> ModuleType:
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pm = load(LESSON)


def is_installed(distribution: str) -> bool:
    """Ask pip's metadata, not the import system: a half-removed package can leave an
    empty folder behind that still "imports" (as a namespace package)."""
    try:
        metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return False
    return True


HAS_HYPOTHESIS = is_installed("hypothesis")


# --- 1. One argument, many values ------------------------------------------------------


@pytest.mark.parametrize("year", [1600, 2000, 2024, 1996])
def test_leap_years(year: int) -> None:
    assert pm.is_leap_year(year)


@pytest.mark.parametrize("year", [1700, 1900, 2023, 2100])
def test_not_leap_years(year: int) -> None:
    assert not pm.is_leap_year(year)


# --- 2. Several arguments + ids: boundary value analysis -------------------------------


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (100, "A"),  # top of the range
        (90, "A"),  # exactly on the boundary
        (89.99, "B"),  # just below it
        (80, "B"),
        (79.99, "C"),
        (70, "C"),
        (0, "F"),  # bottom of the range
    ],
    ids=lambda v: str(v),  # shows up as test_letter_grade[90-A] in -v output
)
def test_letter_grade(score: float, expected: str) -> None:
    assert pm.letter_grade(score) == expected


@pytest.mark.parametrize(
    "score", [-0.01, 100.01, -50], ids=["just-below-0", "just-above-100", "far-below"]
)
def test_letter_grade_rejects_out_of_range(score: float) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        pm.letter_grade(score)


@pytest.mark.parametrize(
    ("password", "expected_problems"),
    [
        pytest.param("Ab1", ["too short"], id="short"),
        pytest.param("abcdefgh1", ["needs an uppercase letter"], id="no-upper"),
        pytest.param("Abcdefgh", ["needs a digit"], id="no-digit"),
        pytest.param("Password1", ["too common"], id="common"),
        pytest.param("abc", ["too short", "needs a digit", "needs an uppercase letter"], id="all"),
        pytest.param("Tr0ub4dor&3", [], id="strong"),
    ],
)
def test_password_problems(password: str, expected_problems: list[str]) -> None:
    assert pm.password_problems(password) == expected_problems


# --- 3. Stacked parametrize: the cartesian product (2 x 3 = 6 tests) -------------------


@pytest.mark.parametrize("digit", ["0", "9"])
@pytest.mark.parametrize("upper", ["A", "M", "Z"])
def test_any_upper_and_digit_combination_is_strong(upper: str, digit: str) -> None:
    assert pm.is_strong(f"{upper}bcdefg{digit}")


# --- 4. Marking a single case: strict xfail documents a known limitation ---------------


@pytest.mark.parametrize(
    "password",
    [
        "qwerty123",
        pytest.param(
            "P@ssw0rd1",
            marks=pytest.mark.xfail(strict=True, reason="leetspeak isn't detected yet"),
            id="leetspeak",
        ),
    ],
)
def test_common_passwords_are_flagged(password: str) -> None:
    # strict=True: if someone fixes the limitation, this XPASSes and FAILS the run,
    # reminding them to remove the marker. A silent xfail would just rot.
    assert "too common" in pm.password_problems(password)


# --- 5. Skipping when an optional tool is missing --------------------------------------


@pytest.mark.skipif(not HAS_HYPOTHESIS, reason="optional: pip install hypothesis")
def test_leap_year_property_decorator_style() -> None:
    hypothesis = pytest.importorskip("hypothesis", minversion="6.0")
    st = pytest.importorskip("hypothesis.strategies")

    def matches_stdlib(year: int) -> None:
        assert pm.is_leap_year(year) == calendar.isleap(year)

    # Property-based test: hypothesis generates many years (and shrinks failures).
    hypothesis.given(st.integers(min_value=1, max_value=9999))(matches_stdlib)()


def test_password_property_inline_style() -> None:
    hypothesis = pytest.importorskip(
        "hypothesis", minversion="6.0"
    )  # skips right here if not installed
    st = pytest.importorskip("hypothesis.strategies")

    def short_is_never_strong(pw: str) -> None:
        assert not pm.is_strong(pw)

    hypothesis.given(st.text(max_size=7))(short_is_never_strong)()


# --- 6. Custom marker: select with -m slow / -m "not slow" ----------------------------


@pytest.mark.slow
def test_leap_year_agrees_with_stdlib_for_every_year() -> None:
    mismatches = [y for y in range(1, 400_001) if pm.is_leap_year(y) != calendar.isleap(y)]
    assert mismatches == []


def test_parametrize_and_markers_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    pm.main()
    assert "leap years: [2000, 2024]" in capsys.readouterr().out
