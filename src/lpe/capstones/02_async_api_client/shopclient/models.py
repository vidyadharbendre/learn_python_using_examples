"""Milestone 1: typed models for the API's data.

Responses are validated (``extra="ignore"``: the API may add fields at any time).
Requests are strict (``extra="forbid"``: our own typos should fail here, not at the API).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Currency = Literal["EUR", "USD", "GBP"]


class Product(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    name: str
    price: Decimal
    currency: Currency
    tags: list[str] = Field(default_factory=list)


class ProductIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(gt=0, decimal_places=2)
    currency: Currency
    tags: list[str] = Field(default_factory=list, max_length=10)

    def to_json(self) -> dict[str, object]:
        return {
            "name": self.name,
            "price": str(self.price),
            "currency": self.currency,
            "tags": self.tags,
        }


class Page(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    items: list[Product]
    next_cursor: str | None = None
