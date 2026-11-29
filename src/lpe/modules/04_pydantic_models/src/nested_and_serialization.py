"""
Lesson 4 — Nested Models and Serialization: Talking to JSON APIs
================================================================

Module 04_pydantic_models · Lesson 4 of 6 · Previous: custom_validators.py · Next: settings_and_config.py

Real payloads are trees: an order has a customer, the customer has an address, the order
has a list of line items. Pydantic validates the **whole tree** in one call and reports
errors with their full path (``items.1.quantity``). The same models also **serialize**
back to JSON, with control over names, formats, and which fields to include.

A common wrinkle: JSON APIs usually use ``camelCase`` (``orderId``) while Python uses
``snake_case`` (``order_id``). **Aliases** bridge the two without renaming your attributes.

What you will learn
-------------------
- Nested models and ``list[Model]``: validation of the whole tree, error paths like
  ``("items", 1, "quantity")``.
- A shared base model with ``ConfigDict(alias_generator=to_camel, ...)`` so every model
  reads and writes camelCase JSON while your code stays snake_case.
- ``validate_by_name`` / ``validate_by_alias``: accept both spellings on input.
- ``model_dump(mode="json", by_alias=True, exclude_none=True)`` and ``model_dump_json()``:
  JSON-safe output (dates -> ISO strings, Decimal -> str).
- ``frozen=True`` (immutable, hashable models) and ``model_copy(update=...)`` to make a
  changed copy.
- ``model_json_schema()``: a JSON Schema generated from your models (FastAPI, module 08,
  uses this for its docs).

Key concepts
------------
nested validation · aliases · serialization modes · immutability · JSON Schema

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 00_basics/files_and_paths.py (JSON).
- pydantic 2.11+ (project dependency; ``validate_by_name`` is new in 2.11).

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/nested_and_serialization.py

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k nested_and_serialization

Try it yourself
---------------
1. Make ``items.1.quantity`` invalid in the sample payload and print ``err.errors()``.
   Find the ``loc`` tuple. How would you show it to an API user?
2. Add ``discount_code: str | None = None`` to ``Order``. Dump with and without
   ``exclude_none=True``.
3. Try ``order.notes = "x"`` on a frozen model. Then use ``model_copy(update=...)``. Why is
   immutability helpful when an object is shared by several parts of a program?

Further reading
---------------
- Nested models:        https://docs.pydantic.dev/latest/concepts/models/#nested-models
- Aliases:              https://docs.pydantic.dev/latest/concepts/alias/
- Serialization:        https://docs.pydantic.dev/latest/concepts/serialization/
- JSON Schema:          https://docs.pydantic.dev/latest/concepts/json_schema/
- JSON Schema spec:     https://json-schema.org/learn/getting-started-step-by-step
"""

import json
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """Shared config for every model that maps to the (camelCase) JSON API."""

    model_config = ConfigDict(
        alias_generator=to_camel,  # order_id <-> "orderId"
        validate_by_name=True,  # input may use "order_id" ...
        validate_by_alias=True,  # ... or "orderId"
        serialize_by_alias=True,  # output uses "orderId" by default
        frozen=True,  # immutable and hashable
        extra="forbid",
    )


class Address(ApiModel):
    street: str
    city: str
    postal_code: str
    country_code: str = "US"


class Customer(ApiModel):
    customer_id: int
    full_name: str
    email: str | None = None
    address: Address  # nested model


class LineItem(ApiModel):
    product_id: str
    quantity: PositiveInt
    unit_price: Decimal

    @property
    def subtotal(self) -> Decimal:
        return self.unit_price * self.quantity


class Order(ApiModel):
    order_id: str
    placed_at: datetime
    customer: Customer
    items: Annotated[list[LineItem], Field(min_length=1)]  # list of nested models
    notes: str | None = None

    @property
    def total(self) -> Decimal:
        return sum((item.subtotal for item in self.items), Decimal("0"))


SAMPLE_PAYLOAD: dict[str, Any] = {
    "orderId": "ORD-1001",
    "placedAt": "2026-11-29T10:15:00Z",
    "customer": {
        "customerId": 7,
        "fullName": "Ada Lovelace",
        "address": {
            "street": "12 St James's Sq",
            "city": "London",
            "postalCode": "SW1Y 4JH",
            "countryCode": "GB",
        },
    },
    "items": [
        {"productId": "TSH-0042", "quantity": 2, "unitPrice": "19.99"},
        {"productId": "MUG-0007", "quantity": "1", "unitPrice": 8.5},
    ],
}


def order_from_api(payload: dict[str, Any]) -> Order:
    return Order.model_validate(payload)


def order_to_api(order: Order) -> dict[str, Any]:
    """JSON-safe dict in the API's camelCase, without null fields."""
    return order.model_dump(mode="json", exclude_none=True)


def main() -> None:
    order = order_from_api(SAMPLE_PAYLOAD)
    print("python side:", order.order_id, order.customer.address.city, "| total:", order.total)
    print("python dump: ", order.items[0].model_dump(by_alias=False))
    print("api JSON:    ", json.dumps(order_to_api(order))[:110], "...")

    # Careful: model_copy does NOT validate `update`. For untrusted values, re-validate:
    # Order.model_validate({**order.model_dump(), "notes": value})
    updated = order.model_copy(update={"notes": "leave at the door"})
    print("copy with notes:", updated.notes, "| original untouched:", order.notes)

    schema = Order.model_json_schema()
    print("JSON Schema required fields:", schema["required"])


if __name__ == "__main__":
    main()
