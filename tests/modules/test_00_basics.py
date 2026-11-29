"""Tests for module 00_basics.

The module folder name starts with a digit (``00_basics``), so it is not importable with a
normal ``import`` statement. Each lesson is loaded from its file path instead.

Run all:        python -m pytest tests/modules/test_00_basics.py
Run one lesson: python -m pytest tests/modules/test_00_basics.py -k strings
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

LESSONS_DIR = Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "00_basics" / "src"


def load_lesson(name: str) -> ModuleType:
    path = LESSONS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"basics_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


variables = load_lesson("variables_and_types")
strings = load_lesson("strings")
data_structures = load_lesson("data_structures")
control_flow = load_lesson("control_flow")
functions = load_lesson("functions")
comprehensions = load_lesson("comprehensions_and_generators")
error_handling = load_lesson("error_handling")
files = load_lesson("files_and_paths")


# --- Lesson 1: variables and types ----------------------------------------------------


def test_variables_describe() -> None:
    assert variables.describe(42) == "42 is int"
    assert variables.describe("hi") == "'hi' is str"


@pytest.mark.parametrize("value", [None, False, 0, 0.0, "", [], {}, set(), ()])
def test_variables_falsy_values(value: object) -> None:
    assert variables.is_truthy(value) is False


def test_variables_floats_and_arithmetic() -> None:
    assert 0.1 + 0.2 != 0.3
    assert variables.floats_equal(0.1 + 0.2, 0.3)
    assert variables.celsius_to_fahrenheit(100) == 212
    assert variables.integer_division(17, 5) == (3, 2)
    assert variables.integer_division(-7, 2) == (-4, 1)


def test_variables_identity_vs_equality() -> None:
    a, b = [1], [1]
    assert a == b
    assert not variables.same_object(a, b)
    assert variables.same_object(a, a)


# --- Lesson 2: strings ----------------------------------------------------------------


def test_strings_normalize_whitespace() -> None:
    assert strings.normalize_whitespace("  a \t b\n\nc ") == "a b c"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Racecar", True), ("A man, a plan, a canal: Panama", True), ("python", False), ("", True)],
)
def test_strings_is_palindrome(text: str, expected: bool) -> None:
    assert strings.is_palindrome(text) is expected


def test_strings_initials_and_price() -> None:
    assert strings.initials("ada king lovelace") == "A.K.L."
    assert strings.format_price(1234567.891) == "1,234,567.89 USD"
    assert strings.format_price(5, "EUR") == "5.00 EUR"


def test_strings_truncate() -> None:
    assert strings.truncate("short", 10) == "short"
    assert strings.truncate("hello world", 8) == "hello..."
    assert len(strings.truncate("x" * 50, 20)) == 20
    with pytest.raises(ValueError):
        strings.truncate("hello", 2)


# --- Lesson 3: data structures --------------------------------------------------------


def test_data_structures_unique_and_counts() -> None:
    assert data_structures.unique_preserve_order([3, 1, 3, 2, 1]) == [3, 1, 2]
    text = "The cat the hat THE bat"
    assert data_structures.word_frequencies(text)["the"] == 3
    assert data_structures.top_words(text, 1) == [("the", 3)]


def test_data_structures_dicts() -> None:
    assert data_structures.invert_dict({"a": 1, "b": 2}) == {1: "a", 2: "b"}
    base = {"debug": False, "port": 80}
    merged = data_structures.merge_dicts(base, {"port": 8080})
    assert merged == {"debug": False, "port": 8080}
    assert base["port"] == 80  # original is untouched


def test_data_structures_sets_chunks_minmax() -> None:
    assert data_structures.common_items([1, 2, 3], [2, 3, 4]) == {2, 3}
    assert data_structures.chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert data_structures.chunk([], 3) == []
    assert data_structures.min_max([4.0, -1.5, 9.25]) == (-1.5, 9.25)
    with pytest.raises(ValueError):
        data_structures.chunk([1], 0)
    with pytest.raises(ValueError):
        data_structures.min_max([])


# --- Lesson 4: control flow -----------------------------------------------------------


def test_control_flow_fizzbuzz() -> None:
    result = control_flow.fizzbuzz(15)
    assert result[:5] == ["1", "2", "Fizz", "4", "Buzz"]
    assert result[-1] == "FizzBuzz"
    assert control_flow.fizzbuzz(0) == []


@pytest.mark.parametrize(
    ("score", "grade"), [(100, "A"), (90, "A"), (89.9, "B"), (75, "C"), (60, "D"), (0, "F")]
)
def test_control_flow_letter_grade(score: float, grade: str) -> None:
    assert control_flow.letter_grade(score) == grade


def test_control_flow_letter_grade_rejects_out_of_range() -> None:
    with pytest.raises(ValueError):
        control_flow.letter_grade(101)


def test_control_flow_loops() -> None:
    assert control_flow.first_negative_index([3, 1, -2, 5]) == 2
    assert control_flow.first_negative_index([1, 2]) is None
    assert [n for n in range(20) if control_flow.is_prime(n)] == [2, 3, 5, 7, 11, 13, 17, 19]
    assert control_flow.collatz_steps(1) == 0
    assert control_flow.collatz_steps(27) == 111
    with pytest.raises(ValueError):
        control_flow.collatz_steps(0)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("go north", "moving north"),
        ("pick up lamp", "picked up lamp"),
        ("quit", "goodbye"),
        ("exit", "goodbye"),
        ("", "no command"),
        ("dance", "unknown command: 'dance'"),
    ],
)
def test_control_flow_match(command: str, expected: str) -> None:
    assert control_flow.describe_command(command) == expected


# --- Lesson 5: functions --------------------------------------------------------------


def test_functions_parameters() -> None:
    assert functions.greet("Ada") == "Hello, Ada!"
    assert functions.greet("Ada", greeting="Hi") == "Hi, Ada!"
    assert functions.apply_discount(80.0, percent=25) == 60.0
    assert functions.total() == 0
    assert functions.total(1, 2, 3.5) == 6.5
    assert functions.build_url("https://x.io") == "https://x.io"
    assert functions.build_url("https://x.io", q="py", page="2") == "https://x.io?page=2&q=py"


def test_functions_keyword_only_is_enforced() -> None:
    with pytest.raises(TypeError):
        # Wrong on purpose: ``percent`` is keyword-only, so Python raises TypeError.
        functions.apply_discount(100, 10)
    with pytest.raises(ValueError):
        functions.apply_discount(100, percent=150)


def test_functions_mutable_default_pitfall() -> None:
    first = functions.append_bad(1)
    second = functions.append_bad(2)
    assert first is second  # the SAME list was reused — that's the bug

    assert functions.append_good(1) == [1]
    assert functions.append_good(2) == [2]


def test_functions_closures_and_higher_order() -> None:
    counter = functions.make_counter()
    assert [counter(), counter(), counter()] == [1, 2, 3]
    assert functions.make_counter()() == 1  # each counter has its own state

    add_one_then_double = functions.compose(lambda x: x * 2, lambda x: x + 1)
    assert add_one_then_double(5) == 12
    assert functions.apply_to_all(lambda x: x * x, [1, 2, 3]) == [1, 4, 9]


# --- Lesson 6: comprehensions and generators ------------------------------------------


def test_comprehensions() -> None:
    assert comprehensions.squares_of_evens(range(7)) == [0, 4, 16, 36]
    assert comprehensions.word_lengths(["hi", "you"]) == {"hi": 2, "you": 3}
    assert comprehensions.flatten([[1, 2], [], [3]]) == [1, 2, 3]


def test_comprehensions_generators() -> None:
    assert comprehensions.take(10, comprehensions.fibonacci()) == [0, 1, 1, 2, 3, 5, 8, 13, 21, 34]
    assert comprehensions.take(0, comprehensions.fibonacci()) == []
    assert list(comprehensions.running_total([5, 10, -3])) == [5, 15, 12]
    assert comprehensions.sum_of_squares(4) == 0 + 1 + 4 + 9


def test_comprehensions_generators_are_lazy() -> None:
    gen = comprehensions.running_total([1, 2])
    assert next(gen) == 1
    assert next(gen) == 3
    with pytest.raises(StopIteration):
        next(gen)


# --- Lesson 7: error handling ---------------------------------------------------------


def test_error_handling_validate_age() -> None:
    assert error_handling.validate_age(30) == 30
    with pytest.raises(error_handling.InvalidAgeError) as exc_info:
        error_handling.validate_age(200)
    assert exc_info.value.age == 200
    assert isinstance(exc_info.value, ValueError)  # hierarchy lets callers catch broadly


def test_error_handling_parse_int() -> None:
    assert error_handling.parse_int("42") == 42
    assert error_handling.parse_int("oops") is None
    assert error_handling.parse_int("oops", default=0) == 0


def test_error_handling_block_order() -> None:
    assert error_handling.safe_divide(10, 2) == (5.0, ["try", "else", "finally"])
    assert error_handling.safe_divide(1, 0) == (None, ["try", "except", "finally"])


def test_error_handling_chaining() -> None:
    assert error_handling.load_port("8080") == 8080
    with pytest.raises(error_handling.ConfigError) as exc_info:
        error_handling.load_port("eighty")
    assert isinstance(exc_info.value.__cause__, ValueError)
    with pytest.raises(error_handling.ConfigError, match="out of range"):
        error_handling.load_port("70000")


# --- Lesson 8: files and paths --------------------------------------------------------


def test_files_text_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "notes.txt"
    files.write_lines(path, ["one", "", "three"])
    assert files.read_lines(path) == ["one", "", "three"]
    assert files.count_non_empty_lines(path) == 2


def test_files_json_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    files.save_json(path, {"debug": True, "retries": 3})
    assert files.load_json(path) == {"debug": True, "retries": 3}


def test_files_json_must_be_object(tmp_path: Path) -> None:
    path = tmp_path / "list.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError):
        files.load_json(path)


def test_files_find_files(tmp_path: Path) -> None:
    files.write_lines(tmp_path / "a.txt", ["x"])
    files.write_lines(tmp_path / "sub" / "b.txt", ["y"])
    files.write_lines(tmp_path / "c.md", ["z"])
    assert files.find_files(tmp_path) == ["a.txt", "sub/b.txt"]


# --- Every lesson's demo runs without errors ------------------------------------------


@pytest.mark.parametrize(
    "lesson",
    [
        variables,
        strings,
        data_structures,
        control_flow,
        functions,
        comprehensions,
        error_handling,
        files,
    ],
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
