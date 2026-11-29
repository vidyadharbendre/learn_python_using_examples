"""
Lesson 2 — O: Open/Closed Principle (OCP)
=========================================

Module 02_solid · Lesson 2 of 6 · Previous: single_responsibility.py · Next: liskov_substitution.py

The principle
-------------
    "Software entities should be open for extension, but closed for modification."
    — Bertrand Meyer

You should be able to add new behaviour (a new discount, a new file format, a new payment
method) by **adding new code**, not by editing code that already works and is tested.

What you will learn
-------------------
- The classic smell: an ``if/elif`` chain on a "type" string that grows forever.
- Replacing the chain with a **Protocol** plus one small class per variant
  (the *Strategy* pattern, covered fully in module 05_design_patterns).
- A **registry** (dict) that maps names to strategies, so new ones plug in.
- That the code using the strategies (``Checkout``) never changes again.

Key concepts
------------
extension points · strategy · polymorphism instead of conditionals · registries

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1 and 01_oop_foundations/polymorphism.py (Protocols).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/open_closed.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k open_closed

Try it yourself
---------------
1. Add a "black_friday" discount (30% off orders over 100) to BOTH versions.
   Count how many existing lines you edited in each.
2. Add a ``CappedDiscount`` that wraps another policy and limits it to a maximum amount.
3. OCP is not "never edit anything". When *is* editing existing code the right call?

Further reading
---------------
- Open/closed principle: https://en.wikipedia.org/wiki/Open%E2%80%93closed_principle
- Strategy pattern:      https://refactoring.guru/design-patterns/strategy
- Replace conditional with polymorphism:
  https://refactoring.guru/replace-conditional-with-polymorphism
"""

from __future__ import annotations

from typing import Protocol

# ======================================================================================
# BEFORE: every new customer type means editing this function
# ======================================================================================


def calculate_discount_bad(customer_type: str, amount: float) -> float:
    if customer_type == "regular":
        return 0.0
    elif customer_type == "premium":
        return amount * 0.10
    elif customer_type == "vip":
        return amount * 0.20
    # adding "student" means editing (and re-testing) this tested function again...
    raise ValueError(f"unknown customer type: {customer_type}")


# ======================================================================================
# AFTER: closed for modification, open for extension
# ======================================================================================


class DiscountPolicy(Protocol):
    def discount(self, amount: float) -> float:
        """Return the discount (not the final price) for an order amount."""
        ...


class NoDiscount:
    def discount(self, amount: float) -> float:
        return 0.0


class PercentageDiscount:
    def __init__(self, percent: float) -> None:
        if not 0 <= percent <= 100:
            raise ValueError("percent must be between 0 and 100")
        self.percent = percent

    def discount(self, amount: float) -> float:
        return round(amount * self.percent / 100, 2)


class ThresholdDiscount:
    """A new rule added later, without touching any class above."""

    def __init__(self, threshold: float, flat_off: float) -> None:
        self.threshold = threshold
        self.flat_off = flat_off

    def discount(self, amount: float) -> float:
        return min(self.flat_off, amount) if amount >= self.threshold else 0.0


class Checkout:
    """Works with ANY DiscountPolicy, including ones not written yet. Never edited again."""

    def __init__(self, policy: DiscountPolicy) -> None:
        self.policy = policy

    def final_price(self, amount: float) -> float:
        if amount < 0:
            raise ValueError("amount cannot be negative")
        return round(amount - self.policy.discount(amount), 2)


# A registry maps configuration names to policies. Extending = adding one entry.
DISCOUNTS: dict[str, DiscountPolicy] = {
    "regular": NoDiscount(),
    "premium": PercentageDiscount(10),
    "vip": PercentageDiscount(20),
}


def register_discount(name: str, policy: DiscountPolicy) -> None:
    if name in DISCOUNTS:
        raise ValueError(f"discount {name!r} already registered")
    DISCOUNTS[name] = policy


def checkout_for(customer_type: str) -> Checkout:
    try:
        return Checkout(DISCOUNTS[customer_type])
    except KeyError:
        raise ValueError(f"unknown customer type: {customer_type}") from None


def main() -> None:
    print("BEFORE premium on 200:", 200 - calculate_discount_bad("premium", 200))
    for name in ("regular", "premium", "vip"):
        print(f"AFTER  {name:8} on 200:", checkout_for(name).final_price(200))

    if "student" not in DISCOUNTS:
        register_discount("student", ThresholdDiscount(threshold=50.0, flat_off=15.0))
    print("NEW    student  on 200:", checkout_for("student").final_price(200))
    print("(no existing class or function was edited to add 'student')")


if __name__ == "__main__":
    main()
