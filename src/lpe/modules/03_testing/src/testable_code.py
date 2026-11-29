"""
Lesson 5 — Writing Testable Code: Time, Randomness, and Environment
===================================================================

Module 03_testing · Lesson 5 of 6 · Previous: mocks_and_doubles.py · Next: tdd_and_coverage.py

    code:  src/lpe/modules/03_testing/src/testable_code.py       (this file)
    tests: tests/modules/03_testing/test_testable_code.py        (the lesson)

Some code is hard to test not because the logic is hard, but because it secretly reaches
out for **hidden inputs**: the current time, random numbers, environment variables. The
result changes every run, so the test can't know the right answer. As in 02_solid, each
section shows a **BEFORE** (hidden input) and an **AFTER** (the input is passed in).

What you will learn
-------------------
- Spotting hidden inputs: ``datetime.now()``, ``date.today()``, ``random``, ``os.environ``.
- Three fixes, from simplest to most flexible:
  1. **Pass the value** in (``greeting(now)``): the function becomes pure.
  2. **Pass a provider** in (``TrialPolicy(today=...)``): a callable that returns "now".
  3. **Pass a seeded object** in (``random.Random(42)``) for repeatable randomness.
- Reading configuration **once, at the edge** (``CouponConfig.from_env``), then passing
  plain values inward.
- "Functional core, imperative shell": pure logic inside, I/O at the boundary.
- Why testing the BEFORE versions needs ``monkeypatch`` tricks, and why that's a smell.

Key concepts
------------
hidden inputs · determinism · pure functions · injection · seeding · config at the edge

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4 and 02_solid/dependency_inversion.py.
- Standard library only (``datetime``, ``random``, ``os``).
- Optional, for real projects: ``time-machine`` or ``freezegun`` freeze the clock when you
  can't change the code. Prefer injection when you can.

How to run
----------
::

    python src/lpe/modules/03_testing/src/testable_code.py

How to test
-----------
::

    python -m pytest tests/modules/03_testing/test_testable_code.py -v

Try it yourself
---------------
1. Run the demo several times: which BEFORE lines change between runs?
2. Write a test for ``greeting_bad`` that passes at 9am AND at 9pm. It's hard, and that
   difficulty is the lesson. Then compare it with the ``greeting`` tests.
3. Add ``is_weekend(today)`` and a ``ShopHours`` class that takes a clock. Test Saturday
   and Monday without waiting for the weekend.

Further reading
---------------
- Gary Bernhardt, "Boundaries" (functional core, imperative shell):
  https://www.destroyallsoftware.com/talks/boundaries
- random.Random and seeding:  https://docs.python.org/3/library/random.html#random.Random
- The Twelve-Factor App, config: https://12factor.net/config
- time-machine (freeze time when you can't inject): https://pypi.org/project/time-machine/
"""

from __future__ import annotations

import os
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# ======================================================================================
# BEFORE: hidden inputs make the answer change from run to run
# ======================================================================================


def greeting_bad() -> str:
    hour = datetime.now().hour  # hidden input: the wall clock
    if hour < 12:
        return "Good morning"
    return "Good afternoon" if hour < 18 else "Good evening"


def is_trial_expired_bad(started: date) -> bool:
    return date.today() - started > timedelta(days=14)  # hidden input + magic number


def roll_dice_bad(count: int) -> list[int]:
    return [random.randint(1, 6) for _ in range(count)]  # hidden global random state


def make_coupon_bad() -> str:
    prefix = os.environ.get("COUPON_PREFIX", "SAVE")  # hidden input: the environment
    return f"{prefix}-{random.randint(1000, 9999)}"


# ======================================================================================
# AFTER: inputs are explicit, so tests can control them
# ======================================================================================


def greeting(now: datetime) -> str:
    """Fix 1: pass the VALUE in. Pure function, trivially testable."""
    if now.hour < 12:
        return "Good morning"
    return "Good afternoon" if now.hour < 18 else "Good evening"


class TrialPolicy:
    """Fix 2: pass a PROVIDER in. Production uses the real clock by default."""

    def __init__(self, length_days: int = 14, today: Callable[[], date] = date.today) -> None:
        self.length = timedelta(days=length_days)
        self._today = today

    def is_expired(self, started: date) -> bool:
        return self._today() - started > self.length

    def days_left(self, started: date) -> int:
        return max(0, (started + self.length - self._today()).days)


def roll_dice(count: int, rng: random.Random) -> list[int]:
    """Fix 3: pass a seeded Random in. Same seed, same rolls, every time."""
    return [rng.randint(1, 6) for _ in range(count)]


@dataclass(frozen=True)
class CouponConfig:
    prefix: str = "SAVE"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> CouponConfig:
        """Read the environment ONCE, at the edge. Tests pass a plain dict."""
        return cls(prefix=env.get("COUPON_PREFIX", cls.prefix))


def make_coupon(config: CouponConfig, rng: random.Random) -> str:
    return f"{config.prefix}-{rng.randint(1000, 9999)}"


def main() -> None:
    print("BEFORE greeting:", greeting_bad(), "(depends on when you run it)")
    print("BEFORE dice:    ", roll_dice_bad(3), "(different every run)")
    print("BEFORE coupon:  ", make_coupon_bad())

    print("AFTER greeting at 08:00:", greeting(datetime(2026, 1, 1, 8, 0)))
    print("AFTER dice, seed 42:   ", roll_dice(3, random.Random(42)), "(same every run)")
    policy = TrialPolicy(today=lambda: date(2026, 3, 20))
    print("AFTER trial started 03-10, days left:", policy.days_left(date(2026, 3, 10)))
    config = CouponConfig.from_env({"COUPON_PREFIX": "VIP"})
    print("AFTER coupon:", make_coupon(config, random.Random(7)))


if __name__ == "__main__":
    main()
