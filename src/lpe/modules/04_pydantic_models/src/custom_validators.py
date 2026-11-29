"""
Lesson 3 — Custom Validators: Rules That Types Can't Express
============================================================

Module 04_pydantic_models · Lesson 3 of 6 · Previous: field_constraints.py · Next: nested_and_serialization.py

Constraints (lesson 2) cover single values. Some rules need code: "normalise the username
to lowercase", "the two passwords must match", "check-out must be after check-in". Pydantic
runs your validator functions as part of validation, so a model that exists is a model
that obeys **all** its rules.

What you will learn
-------------------
- ``@field_validator("field")`` in **after** mode (default: runs on the already-typed
  value) and **before** mode (runs on the raw input, to clean it up first).
- Raising ``ValueError`` inside a validator: pydantic turns it into a ``ValidationError``
  with the right field location.
- ``@model_validator(mode="after")`` for **cross-field** rules (needs several fields).
- Reusable validators with ``Annotated[str, AfterValidator(func)]`` (``CountryCode``).
- ``@computed_field``: derived values (``nights``, ``total``) that appear in ``model_dump()``.
- Order of execution: before-validators -> type validation -> after-validators -> model
  validator.

Key concepts
------------
field validators · before vs after · model validators · cross-field rules · computed fields

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 01_oop_foundations/class_and_static_methods.py
  (validators are ``@classmethod``) and encapsulation.py (``@property``).
- pydantic 2.11+ (project dependency). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/custom_validators.py

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k custom_validators

Try it yourself
---------------
1. Add a rule to ``SignupForm``: the password must not contain the username.
   Should it be a field validator or a model validator? Why?
2. Add ``max_nights = 30`` to ``Booking`` and reject longer stays.
3. Remove ``mode="before"`` from ``normalise_username`` and pass ``"  ADA  "``. Which
   validator now sees the spaces, and why does it matter for ``isalnum()``?

Further reading
---------------
- Validators:          https://docs.pydantic.dev/latest/concepts/validators/
- Computed fields:     https://docs.pydantic.dev/latest/concepts/fields/#the-computed_field-decorator
- Annotated validators: https://docs.pydantic.dev/latest/concepts/validators/#field-validators
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    SecretStr,
    ValidationError,
    computed_field,
    field_validator,
    model_validator,
)

KNOWN_COUNTRIES = frozenset({"DE", "FR", "GB", "IN", "JP", "US"})


def _check_country(code: str) -> str:
    code = code.upper()
    if code not in KNOWN_COUNTRIES:
        raise ValueError(f"unknown country code {code!r}")
    return code


# A reusable validated type: any model can use CountryCode and get the same rule.
CountryCode = Annotated[str, AfterValidator(_check_country)]


class SignupForm(BaseModel):
    username: Annotated[str, Field(min_length=3, max_length=20)]
    password: SecretStr  # never shown in repr/str/logs (lesson 5 uses it for API keys)
    password_confirm: SecretStr
    country: CountryCode

    @field_validator("username", mode="before")
    @classmethod
    def normalise_username(cls, value: object) -> object:
        """BEFORE mode: gets the raw input (might not even be a str yet)."""
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("username")
    @classmethod
    def username_is_alphanumeric(cls, value: str) -> str:
        """AFTER mode (default): value is already a validated str."""
        if not value.isalnum():
            raise ValueError("username may only contain letters and digits")
        return value

    @field_validator("password")
    @classmethod
    def password_is_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 8:
            raise ValueError("password must be at least 8 characters")
        return value

    @model_validator(mode="after")
    def passwords_match(self) -> Self:
        """Cross-field rule: runs once all fields are valid."""
        if self.password.get_secret_value() != self.password_confirm.get_secret_value():
            raise ValueError("passwords do not match")
        return self


class Booking(BaseModel):
    guest: str
    check_in: date
    check_out: date
    nightly_rate: Annotated[Decimal, Field(gt=0, decimal_places=2)]

    @model_validator(mode="after")
    def check_out_after_check_in(self) -> Self:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self

    @computed_field  # type: ignore[prop-decorator]  # mypy doesn't model decorated properties
    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> Decimal:
        return self.nightly_rate * self.nights


def main() -> None:
    form = SignupForm.model_validate(
        {
            "username": "  AdaL  ",
            "password": "s3cret-pw",  # pragma: allowlist secret
            "password_confirm": "s3cret-pw",  # pragma: allowlist secret
            "country": "gb",
        }
    )
    print("signup:", form)  # note the hidden passwords
    print("username normalised:", form.username, "| country:", form.country)

    booking = Booking.model_validate(
        {
            "guest": "Ada",
            "check_in": "2026-07-01",
            "check_out": "2026-07-04",
            "nightly_rate": "120.00",
        }
    )
    print("booking dump:", booking.model_dump())  # computed fields included

    for bad in (
        {
            "username": "ada!",
            "password": "short",  # pragma: allowlist secret
            "password_confirm": "short",  # pragma: allowlist secret
            "country": "XX",
        },
        {
            "username": "ada",
            "password": "longenough1",  # pragma: allowlist secret
            "password_confirm": "different1",  # pragma: allowlist secret
            "country": "US",
        },
    ):
        try:
            SignupForm.model_validate(bad)
        except ValidationError as err:
            print("rejected:", [e["msg"] for e in err.errors()])


if __name__ == "__main__":
    main()
