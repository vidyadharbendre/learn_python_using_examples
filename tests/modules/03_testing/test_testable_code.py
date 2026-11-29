"""Lesson 5 tests — testable code.

Code under test: src/lpe/modules/03_testing/src/testable_code.py

Compare the two halves of this file:
- AFTER tests just pass values in. Short, obvious, no tricks.
- BEFORE tests have to monkeypatch module internals (``datetime``, ``random``) to get a
  predictable answer. They work, but they are coupled to HOW the code is written: rename
  an import and they break. That pain is the signal to refactor.

Run:  python -m pytest tests/modules/03_testing/test_testable_code.py -v
"""

from __future__ import annotations

import importlib.util
import random
import sys
from datetime import date, datetime
from pathlib import Path
from types import ModuleType

import pytest

LESSON = Path(__file__).resolve().parents[3] / "src/lpe/modules/03_testing/src/testable_code.py"


def load(path: Path) -> ModuleType:
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # required by @dataclass
    spec.loader.exec_module(module)
    return module


tc = load(LESSON)


# --- AFTER: explicit inputs -------------------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (0, "Good morning"),
        (11, "Good morning"),
        (12, "Good afternoon"),
        (17, "Good afternoon"),
        (18, "Good evening"),
        (23, "Good evening"),
    ],
)
def test_greeting_for_every_boundary(hour: int, expected: str) -> None:
    assert tc.greeting(datetime(2026, 6, 1, hour, 30)) == expected


def test_trial_policy_with_fixed_today() -> None:
    policy = tc.TrialPolicy(length_days=14, today=lambda: date(2026, 3, 15))
    assert policy.is_expired(date(2026, 3, 1)) is False  # exactly 14 days: still active
    assert policy.is_expired(date(2026, 2, 28)) is True
    assert policy.days_left(date(2026, 3, 10)) == 9


def test_trial_policy_lets_time_move() -> None:
    today = date(2026, 1, 1)
    policy = tc.TrialPolicy(length_days=1, today=lambda: today)
    assert not policy.is_expired(date(2026, 1, 1))
    today = date(2026, 1, 3)  # the lambda reads the variable each call: time "passes"
    assert policy.is_expired(date(2026, 1, 1))
    assert policy.days_left(date(2026, 1, 1)) == 0


def test_same_seed_same_rolls() -> None:
    assert tc.roll_dice(5, random.Random(42)) == tc.roll_dice(5, random.Random(42))


def test_rolls_are_always_between_one_and_six() -> None:
    rolls = tc.roll_dice(1000, random.Random(0))
    assert set(rolls) == {1, 2, 3, 4, 5, 6}


def test_coupon_config_from_a_plain_dict() -> None:
    assert tc.CouponConfig.from_env({"COUPON_PREFIX": "VIP"}).prefix == "VIP"
    assert tc.CouponConfig.from_env({}).prefix == "SAVE"


def test_make_coupon_is_deterministic_with_a_seed() -> None:
    coupon = tc.make_coupon(tc.CouponConfig("VIP"), random.Random(7))
    assert coupon == tc.make_coupon(tc.CouponConfig("VIP"), random.Random(7))
    prefix, number = coupon.split("-")
    assert prefix == "VIP"
    assert 1000 <= int(number) <= 9999


# --- BEFORE: testable only by patching internals -----------------------------------------


def test_greeting_bad_needs_a_patched_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> FrozenDatetime:
            return cls(2026, 6, 1, 9, 0)

    # Works only because we know the module did `from datetime import datetime`.
    monkeypatch.setattr(tc, "datetime", FrozenDatetime)
    assert tc.greeting_bad() == "Good morning"


def test_roll_dice_bad_needs_patched_global_random(monkeypatch: pytest.MonkeyPatch) -> None:
    # Patches the GLOBAL random module for the duration of the test. Anything else that
    # uses random.randint meanwhile is affected too.
    monkeypatch.setattr(tc.random, "randint", lambda a, b: 4)
    assert tc.roll_dice_bad(3) == [4, 4, 4]


def test_make_coupon_bad_needs_env_and_random_patched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COUPON_PREFIX", "VIP")
    monkeypatch.setattr(tc.random, "randint", lambda a, b: 1234)
    assert tc.make_coupon_bad() == "VIP-1234"


def test_testable_code_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    tc.main()
    assert "days left: 4" in capsys.readouterr().out
