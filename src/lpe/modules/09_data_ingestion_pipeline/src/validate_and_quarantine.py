"""
Lesson 2 — Validate and Quarantine: Keep the Good, Explain the Bad, Never Lose Either
=====================================================================================

Module 09_data_ingestion_pipeline · Lesson 2 of 6 · Previous: reading_sources.py · Next: transform_and_enrich.py

Real-world data is messy: amounts like ``"12,50"``, dates in three formats, a missing
customer ID, a currency called ``"EURO"``. A pipeline has three options for each bad
record, and only one is good:

1. **Crash** on the first bad record: one typo blocks millions of good rows. Bad.
2. **Silently skip** it: data disappears and nobody knows. Worse.
3. **Quarantine** it: write it to a *dead-letter* file with the exact reason and its
   origin, keep processing, and report the counts. Then a human (or a fix-and-replay
   job) can deal with it. **Good.**

But quarantining has a limit. If 40% of a file is bad, the file is probably broken
(wrong format, shifted columns), and loading the other 60% would be misleading. An
**error budget** stops the run when the reject rate is too high.

What you will learn
-------------------
- A strict pydantic model for the *clean* shape (module 04), with ``mode="before"``
  validators that accept common real-world variants (``"12,50"``, ``" eur "``,
  ``"30/11/2026"``) while rejecting genuinely bad values.
- ``validate_records``: a generator that yields ``Accepted`` or ``Rejected`` results,
  never raises for a bad record, and keeps the origin (file:line) of each.
- A **dead-letter queue** as a JSON Lines file: the raw record, the errors, the origin,
  and when it was rejected, so it can be fixed and replayed later.
- An **error budget**: fail the run if more than N% of records are rejected, *after*
  checking a minimum sample size.
- A run summary with counts per error type.

Key concepts
------------
schema validation · coercion vs rejection · quarantine · dead-letter queue · provenance ·
error budget · fail fast vs fail safe

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 04_pydantic_models (validators, ``ValidationError``).
- pydantic (a project dependency). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/09_data_ingestion_pipeline/src/validate_and_quarantine.py

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k validate_and_quarantine

Try it yourself
---------------
1. Accept amounts with thousands separators (``"1.234,56"`` and ``"1,234.56"``). How do
   you tell which is which? When should you refuse to guess?
2. Write ``replay_dead_letters(path)``: re-validate quarantined records (after someone
   fixed the model or the data) and report how many now pass.
3. Change the error budget to also fail when a single error type (say ``missing``) is
   more than 10% of records. What kind of upstream problem would that catch?

Further reading
---------------
- pydantic validators:   https://docs.pydantic.dev/latest/concepts/validators/
- Dead letter queue:     https://en.wikipedia.org/wiki/Dead_letter_queue
- "Data validation in pipelines" (Great Expectations' concepts, for scale):
  https://docs.greatexpectations.io/docs/
- Alexis King, "Parse, don't validate":
  https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

# ======================================================================================
# The clean shape, with lenient-but-safe input handling
# ======================================================================================

Currency = Literal["EUR", "USD", "GBP", "INR"]
CURRENCY_ALIASES = {"EURO": "EUR", "€": "EUR", "$": "USD", "US$": "USD", "£": "GBP", "₹": "INR"}
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y")  # ISO first; ambiguous US m/d/Y is NOT accepted


class Transaction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", str_strip_whitespace=True)

    transaction_id: str = Field(pattern=r"^T-\d{4,}$")
    customer_id: str = Field(min_length=1)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: Currency
    booked_on: date

    @field_validator("amount", mode="before")
    @classmethod
    def decimal_comma(cls, value: Any) -> Any:
        """Accept "12,50" (decimal comma). Reject "1,234.56": ambiguous, so don't guess."""
        if isinstance(value, str):
            text = value.strip().replace(" ", "")
            if text.count(",") == 1 and "." not in text:
                text = text.replace(",", ".")
            try:
                return Decimal(text)
            except InvalidOperation:
                return value  # let pydantic report it as a normal decimal error
        return value

    @field_validator("amount")  # after mode (the default): runs on the validated Decimal
    @classmethod
    def two_decimal_places(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))  # "5" -> 5.00: one canonical form for every amount

    @field_validator("currency", mode="before")
    @classmethod
    def normalise_currency(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip().upper()
            return CURRENCY_ALIASES.get(text, text)
        return value

    @field_validator("booked_on", mode="before")
    @classmethod
    def parse_date(cls, value: Any) -> Any:
        if isinstance(value, str):
            for fmt in DATE_FORMATS:
                try:
                    return datetime.strptime(value.strip(), fmt).date()
                except ValueError:
                    continue
        return value  # pydantic produces the error if no format matched


# ======================================================================================
# Validation results: every input record becomes exactly one of these
# ======================================================================================


@dataclass(frozen=True)
class Accepted:
    record: Transaction
    origin: str


@dataclass(frozen=True)
class Rejected:
    raw: dict[str, Any]
    origin: str
    errors: list[dict[str, str]]  # [{"field": "amount", "type": "decimal_parsing", "msg": "..."}]

    def to_dead_letter(self) -> dict[str, Any]:
        return {
            "origin": self.origin,
            "rejected_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "errors": self.errors,
            "raw": self.raw,
        }


Result = Accepted | Rejected


def validate_records(records: Iterable[tuple[dict[str, Any], str]]) -> Iterator[Result]:
    """``records`` are (raw_dict, origin) pairs. Never raises for a bad record."""
    for raw, origin in records:
        try:
            yield Accepted(Transaction.model_validate(raw), origin)
        except ValidationError as err:
            errors = [
                {
                    "field": ".".join(str(p) for p in e["loc"]) or "<record>",
                    "type": e["type"],
                    "msg": e["msg"],
                }
                for e in err.errors()
            ]
            yield Rejected(raw, origin, errors)


# ======================================================================================
# Quarantine (dead-letter file) and the error budget
# ======================================================================================


class ErrorBudgetExceeded(Exception):
    pass


@dataclass
class ValidationReport:
    accepted: int = 0
    rejected: int = 0
    error_types: Counter[str] = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return self.accepted + self.rejected

    @property
    def reject_rate(self) -> float:
        return self.rejected / self.total if self.total else 0.0


@dataclass
class Quarantine:
    """Splits a stream of results: accepted records flow on, rejected ones go to a file."""

    dead_letter_path: Path
    max_reject_rate: float = 0.05
    min_sample: int = 20  # don't judge the rate on the first 3 records
    report: ValidationReport = field(default_factory=ValidationReport)

    def filter(self, results: Iterable[Result]) -> Iterator[Transaction]:
        with self.dead_letter_path.open("a", encoding="utf-8") as dead_letters:
            for result in results:
                if isinstance(result, Accepted):
                    self.report.accepted += 1
                    yield result.record
                else:
                    self.report.rejected += 1
                    self.report.error_types.update(
                        f"{e['field']}:{e['type']}" for e in result.errors
                    )
                    dead_letters.write(json.dumps(result.to_dead_letter(), default=str) + "\n")
                self._check_budget()

    def _check_budget(self) -> None:
        if self.report.total >= self.min_sample and self.report.reject_rate > self.max_reject_rate:
            raise ErrorBudgetExceeded(
                f"{self.report.rejected}/{self.report.total} records rejected "
                f"({self.report.reject_rate:.0%} > {self.max_reject_rate:.0%}); stopping the run. "
                f"Top errors: {self.report.error_types.most_common(3)}"
            )


def read_dead_letters(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# ======================================================================================
# Demo
# ======================================================================================

SAMPLE: list[dict[str, Any]] = [
    {
        "transaction_id": "T-1001",
        "customer_id": "C1",
        "amount": "19.99",
        "currency": "EUR",
        "booked_on": "2026-11-30",
    },
    {
        "transaction_id": "T-1002",
        "customer_id": "C2",
        "amount": "12,50",
        "currency": " eur ",
        "booked_on": "30/11/2026",
    },
    {
        "transaction_id": "T-1003",
        "customer_id": "C3",
        "amount": "5",
        "currency": "£",
        "booked_on": "29.11.2026",
    },
    {
        "transaction_id": "T-1004",
        "customer_id": "",
        "amount": "-3",
        "currency": "EUR",
        "booked_on": "2026-11-30",
    },
    {
        "transaction_id": "X-1",
        "customer_id": "C5",
        "amount": "1,234.56",
        "currency": "YEN",
        "booked_on": "11/30/2026",
    },
    {"transaction_id": "T-1006", "customer_id": "C6", "currency": "USD", "booked_on": "2026-11-28"},
]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        dead_letter_path = Path(tmp) / "rejected.jsonl"
        quarantine = Quarantine(dead_letter_path, max_reject_rate=0.6, min_sample=1)
        results = validate_records((raw, f"sample.csv:{i + 2}") for i, raw in enumerate(SAMPLE))
        for transaction in quarantine.filter(results):
            print(
                f"ok   {transaction.transaction_id} {transaction.amount:>6} {transaction.currency} {transaction.booked_on}"
            )
        for letter in read_dead_letters(dead_letter_path):
            fields = ", ".join(f"{e['field']} ({e['type']})" for e in letter["errors"])
            print(f"BAD  {letter['origin']:14} {fields}")
        r = quarantine.report
        print(f"\naccepted={r.accepted} rejected={r.rejected} reject rate={r.reject_rate:.0%}")
        print("error types:", dict(r.error_types))

        print("\n— error budget: a file where most rows are broken —")
        broken = [{"transaction_id": f"T-{2000 + i}", "amount": "n/a"} for i in range(30)]
        strict = Quarantine(Path(tmp) / "rejected2.jsonl", max_reject_rate=0.05, min_sample=20)
        try:
            for _ in strict.filter(
                validate_records((raw, f"broken.csv:{i}") for i, raw in enumerate(broken))
            ):
                pass
        except ErrorBudgetExceeded as err:
            print("stopped:", err)


if __name__ == "__main__":
    main()
