"""
Lesson 2 — Field Constraints: Saying Exactly What Valid Data Looks Like
=======================================================================

Module 04_pydantic_models · Lesson 2 of 6 · Previous: model_basics.py · Next: custom_validators.py

``price: float`` accepts ``-5`` and ``1e308``. Real rules are stricter: prices are never
negative and have two decimal places; a SKU looks like ``ABC-1234``; a status is one of
three words. Pydantic lets you write those rules **declaratively**, next to the type,
instead of in ``if`` statements scattered around the code.

What you will learn
-------------------
- ``Field(...)`` constraints: ``gt/ge/lt/le``, ``min_length/max_length``, ``pattern``,
  ``max_digits/decimal_places``, plus ``description`` and ``examples`` for docs.
- ``Annotated[type, Field(...)]`` to build **reusable constrained types** (``Sku``, ``Money``).
- ``Decimal`` for money (never ``float``: ``0.1 + 0.2 != 0.3``, see 03_testing lesson 1).
- Choices: ``Literal["draft", "active"]`` and ``StrEnum``.
- ``model_config = ConfigDict(...)``: ``extra="forbid"`` (reject unknown keys, catches
  typos like ``"prise"``), ``str_strip_whitespace``, and ``strict=True`` (no coercion).
- Lax vs strict mode: when ``"42"`` -> ``42`` is helpful (web forms, env vars) and when it
  hides bugs (internal APIs).

Key concepts
------------
declarative validation · constrained types · Annotated · Decimal · ConfigDict · strict mode

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 01_oop_foundations/dataclasses_and_enums.py (StrEnum).
- pydantic 2.11+ (project dependency). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/field_constraints.py

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k field_constraints

Try it yourself
---------------
1. Add ``weight_kg: Annotated[float, Field(gt=0, le=1000)]`` and test the boundaries
   (0, 0.001, 1000, 1000.1). Lesson 3 of 03_testing shows how to parametrize them.
2. Remove ``extra="forbid"`` and validate ``{"prise": 9.99, ...}``. What happens to the
   misspelled key? Which behaviour would you want for an API you own? For one you call?
3. Print ``Product.model_json_schema()``. Find where your constraints ended up.

Further reading
---------------
- Fields and constraints:   https://docs.pydantic.dev/latest/concepts/fields/
- Strict mode:              https://docs.pydantic.dev/latest/concepts/strict_mode/
- Model config options:     https://docs.pydantic.dev/latest/api/config/
- decimal module:           https://docs.python.org/3/library/decimal.html
"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# Reusable constrained types: define once, use in many models.
Sku = Annotated[str, Field(pattern=r"^[A-Z]{3}-\d{4}$", examples=["TSH-0042"])]
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
Quantity = Annotated[int, Field(ge=0, le=100_000)]


class Size(StrEnum):
    SMALL = "S"
    MEDIUM = "M"
    LARGE = "L"


class Product(BaseModel):
    model_config = ConfigDict(
        extra="forbid",  # unknown keys are errors, not silently dropped
        str_strip_whitespace=True,  # "  Tee  " -> "Tee"
    )

    sku: Sku
    name: Annotated[str, Field(min_length=2, max_length=80)]
    price: Money
    stock: Quantity = 0
    size: Size | None = None
    status: Literal["draft", "active", "archived"] = "draft"
    tags: list[str] = Field(default_factory=list, max_length=5, description="at most 5 tags")


class StrictCounter(BaseModel):
    """Strict mode: no type conversion at all. "3" is rejected for an int."""

    model_config = ConfigDict(strict=True)

    count: int
    label: str


def parse_product(data: dict[str, Any]) -> Product:
    return Product.model_validate(data)


def error_types(err: ValidationError) -> dict[str, str]:
    """Map field name -> pydantic's machine-readable error type (stable, good for tests)."""
    return {".".join(str(p) for p in e["loc"]): e["type"] for e in err.errors()}


def main() -> None:
    tee = parse_product(
        {"sku": "TSH-0042", "name": "  Tee  ", "price": "19.99", "size": "M", "status": "active"}
    )
    print("valid:", tee)
    print("price is a", type(tee.price).__name__, "->", tee.price * 3)

    bad = {"sku": "tsh42", "name": "T", "price": "-1.999", "stock": 5, "prise": 9, "size": "XL"}
    try:
        parse_product(bad)
    except ValidationError as err:
        print("invalid:", error_types(err))

    print("strict accepts 3:  ", StrictCounter.model_validate({"count": 3, "label": "ok"}).count)
    try:
        StrictCounter.model_validate({"count": "3", "label": "x"})
    except ValidationError as err:
        print("strict rejects '3':", error_types(err))


if __name__ == "__main__":
    main()
