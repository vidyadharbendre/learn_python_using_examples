"""
Lesson 6 — Pydantic in Practice: Processing a Batch of Webhook Events
=====================================================================

Module 04_pydantic_models · Lesson 6 of 6 · Previous: settings_and_config.py · Next module: 05_design_patterns

A payment provider POSTs a batch of JSON events to your server. Each has a ``type`` field
that decides its shape: a ``payment.succeeded`` event has an amount, a ``payment.failed``
event has a reason. Some events will be malformed. The goal:

1. **Validate at the edge**: turn raw dicts into precise, typed event objects.
2. **Don't let one bad event sink the batch**: collect errors, keep the good events.
3. **Trust the objects inside**: business logic uses ``match`` on typed events, with no
   ``.get()`` calls or ``isinstance`` checks on dicts.

What you will learn
-------------------
- **Discriminated unions**: ``Annotated[A | B | C, Field(discriminator="type")]`` picks the
  right model from the ``type`` field (fast, with clear errors).
- ``TypeAdapter``: validate things that aren't a ``BaseModel`` (a union, a ``list[...]``).
- Partial success: validate item by item and report failures with their index.
- Structural pattern matching (``match``/``case``) on pydantic models.
- Reporting errors in a form an API caller can act on.
- The shape of a robust boundary: **raw input -> validate -> typed core -> output**.

Key concepts
------------
discriminated unions · TypeAdapter · partial failure · validate at the edge · match/case

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5. 00_basics/control_flow.py (``match``).
- pydantic 2.11+ (project dependency). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/pydantic_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k pydantic_in_practice

Try it yourself
---------------
1. Add a ``DisputeOpened`` event (``type: "dispute.opened"``, ``payment_id``, ``amount``).
   How many places did you have to change? What does mypy say if you forget a ``case``?
2. Make ``parse_events`` reject a batch with duplicate ``event_id`` values.
3. Replace the per-item loop with ``TypeAdapter(list[Event]).validate_python(raw)``. What
   happens to the good events when one is bad? When is all-or-nothing the right choice?

Further reading
---------------
- Discriminated unions:  https://docs.pydantic.dev/latest/concepts/unions/#discriminated-unions
- TypeAdapter:           https://docs.pydantic.dev/latest/concepts/type_adapter/
- PEP 636, match tutorial: https://peps.python.org/pep-0636/
- Alexis King, "Parse, don't validate":
  https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, assert_never

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

Currency = Literal["EUR", "GBP", "INR", "USD"]
Amount = Annotated[Decimal, Field(gt=0, decimal_places=2)]


class EventBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str
    created_at: datetime


class PaymentSucceeded(EventBase):
    type: Literal["payment.succeeded"]
    payment_id: str
    amount: Amount
    currency: Currency


class PaymentFailed(EventBase):
    type: Literal["payment.failed"]
    payment_id: str
    reason: str


class RefundIssued(EventBase):
    type: Literal["refund.issued"]
    refund_id: str
    payment_id: str
    amount: Amount
    currency: Currency


# The discriminator tells pydantic to look at "type" FIRST and validate against only
# the matching model, instead of trying every member of the union.
Event = Annotated[PaymentSucceeded | PaymentFailed | RefundIssued, Field(discriminator="type")]
EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)


@dataclass
class ParseReport:
    events: list[Event] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def parse_events(raw_events: list[dict[str, Any]]) -> ParseReport:
    """Validate each event on its own, so one bad event doesn't reject the whole batch."""
    report = ParseReport()
    for index, raw in enumerate(raw_events):
        try:
            report.events.append(EVENT_ADAPTER.validate_python(raw))
        except ValidationError as err:
            for e in err.errors():
                where = ".".join(str(part) for part in e["loc"]) or "<event>"
                report.errors.append(f"event[{index}] {where}: {e['msg']}")
    return report


def describe(event: Event) -> str:
    """Typed core: no dict lookups, and mypy checks every event type is handled."""
    match event:
        case PaymentSucceeded(payment_id=pid, amount=amount, currency=currency):
            return f"{pid}: received {amount} {currency}"
        case PaymentFailed(payment_id=pid, reason=reason):
            return f"{pid}: FAILED ({reason})"
        case RefundIssued(payment_id=pid, amount=amount, currency=currency):
            return f"{pid}: refunded {amount} {currency}"
        case _:
            assert_never(event)  # mypy error here if a new event type isn't handled


def net_revenue(events: list[Event]) -> dict[str, Decimal]:
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    for event in events:
        if isinstance(event, PaymentSucceeded):
            totals[event.currency] += event.amount
        elif isinstance(event, RefundIssued):
            totals[event.currency] -= event.amount
    return dict(totals)


SAMPLE_BATCH: list[dict[str, Any]] = [
    {
        "type": "payment.succeeded",
        "event_id": "ev_1",
        "created_at": "2026-11-29T09:00:00Z",
        "payment_id": "pay_1",
        "amount": "50.00",
        "currency": "USD",
    },
    {
        "type": "payment.failed",
        "event_id": "ev_2",
        "created_at": "2026-11-29T09:01:00Z",
        "payment_id": "pay_2",
        "reason": "card_declined",
    },
    {
        "type": "refund.issued",
        "event_id": "ev_3",
        "created_at": "2026-11-29T09:02:00Z",
        "refund_id": "re_1",
        "payment_id": "pay_1",
        "amount": "12.50",
        "currency": "USD",
    },
    {
        "type": "payment.succeeded",
        "event_id": "ev_4",
        "created_at": "2026-11-29T09:03:00Z",
        "payment_id": "pay_3",
        "amount": "-5",
        "currency": "XYZ",
    },  # bad amount + currency
    {"type": "payment.exploded", "event_id": "ev_5", "created_at": "2026-11-29T09:04:00Z"},
]


def main() -> None:
    report = parse_events(SAMPLE_BATCH)
    print(f"parsed {len(report.events)} of {len(SAMPLE_BATCH)} events")
    for event in report.events:
        print("  ", describe(event))
    print("errors:")
    for line in report.errors:
        print("  ", line)
    print("net revenue:", net_revenue(report.events))


if __name__ == "__main__":
    main()
