"""
Lesson 1 — Pydantic Model Basics: Validated Data Classes
========================================================

Module 04_pydantic_models · Lesson 1 of 6 · Next: field_constraints.py

Type hints in plain Python are *promises*, not checks: a ``@dataclass`` with ``id: int``
happily stores ``"42"``. Pydantic turns type hints into **runtime validation**. You
declare the shape of your data once, and every time data comes in (JSON from an API, a
form, a config file) pydantic checks it, converts what it safely can (``"42"`` -> ``42``),
and raises one clear ``ValidationError`` listing *everything* that is wrong.

What you will learn
-------------------
- Declaring a model with ``BaseModel`` and type hints; required vs optional fields.
- **Validation and coercion**: ``"42"`` becomes ``42``, ``"2026-01-31"`` becomes a ``date``.
- Creating models from untrusted data: ``model_validate(dict)`` and
  ``model_validate_json(str)``.
- Reading ``ValidationError.errors()``: the location, message, and bad input of each problem.
- Going back out: ``model_dump()`` (dict) and ``model_dump_json()`` (JSON string).
- Safe mutable defaults (pydantic copies them) and ``Field(default_factory=...)``.
- Where pydantic fits: **validate at the edges** of your program, then trust the objects.

Key concepts
------------
runtime validation · coercion · ValidationError · parsing vs constructing · serialization

Prerequisites
-------------
- Python 3.11 or newer. 01_oop_foundations/dataclasses_and_enums.py; module 03 for tests.
- **pydantic v2** (a project dependency). Check: ``python -c "import pydantic; print(pydantic.VERSION)"``
  should print 2.11 or newer. If missing, from the repo root: ``pip install -e ".[dev]"``
- Beware old tutorials: pydantic **v1** used ``.dict()``, ``.json()``, ``parse_obj()`` and
  ``@validator``. v2 renamed them to ``model_dump()``, ``model_dump_json()``,
  ``model_validate()`` and ``@field_validator``.

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/model_basics.py

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k model_basics

Try it yourself
---------------
1. Validate ``{"id": "abc", "name": "", "email": 5}``. How many errors do you get, and in
   what order? (Pydantic reports all of them, not just the first.)
2. Add ``age: int | None = None`` and try ``"age": "3.5"`` and ``"age": 3.0``. Which pass?
3. Mutate ``user.id = "oops"`` after creation. Is it validated? (See lesson 4's
   ``frozen`` and ``validate_assignment`` options.)

Further reading
---------------
- Pydantic docs, Models:            https://docs.pydantic.dev/latest/concepts/models/
- Validation errors explained:      https://docs.pydantic.dev/latest/errors/validation_errors/
- Conversion table (what coerces):  https://docs.pydantic.dev/latest/concepts/conversion_table/
- Migrating from v1:                https://docs.pydantic.dev/latest/migration/
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, Field, ValidationError

# ======================================================================================
# BEFORE: a dataclass trusts whatever it is given
# ======================================================================================


@dataclass
class UserRecord:
    id: int
    name: str
    signup_date: date | None = None


# ======================================================================================
# AFTER: a pydantic model validates (and converts) its input
# ======================================================================================


class User(BaseModel):
    id: int  # required: no default
    name: str
    email: str
    signup_date: date | None = None  # optional: may be missing or null
    is_active: bool = True
    tags: list[str] = []  # safe in pydantic: each instance gets its own copy
    roles: list[str] = Field(default_factory=lambda: ["reader"])  # computed default


def parse_user(data: dict[str, Any]) -> User:
    """Untrusted dict (e.g. decoded JSON) -> validated User, or ValidationError."""
    return User.model_validate(data)


def parse_user_json(raw: str | bytes) -> User:
    """Validate straight from JSON text: faster than json.loads + model_validate."""
    return User.model_validate_json(raw)


def describe_errors(err: ValidationError) -> list[str]:
    """Turn a ValidationError into short, human-friendly lines like 'id: ...'."""
    return [
        f"{'.'.join(str(part) for part in e['loc']) or '<root>'}: {e['msg']}" for e in err.errors()
    ]


def main() -> None:
    record = UserRecord(id="42", name="Ada")  # type: ignore[arg-type]  # mypy catches it; Python doesn't
    print("BEFORE dataclass id:", repr(record.id), "<- still a str, nobody checked")

    user = parse_user(
        {"id": "42", "name": "Ada", "email": "ada@example.com", "signup_date": "2026-01-31"}
    )
    print("AFTER  pydantic id:  ", repr(user.id), "| signup_date:", repr(user.signup_date))
    print("model_dump():        ", user.model_dump())
    print("model_dump_json():   ", user.model_dump_json(include={"id", "name"}))

    try:
        parse_user({"id": "not-a-number", "signup_date": "31/01/2026"})
    except ValidationError as err:
        print(f"{err.error_count()} errors:")
        for line in describe_errors(err):
            print("  -", line)


if __name__ == "__main__":
    main()
