"""
Lesson 3 — Transform and Enrich: Composable Generator Stages
============================================================

Module 09_data_ingestion_pipeline · Lesson 3 of 6 · Previous: validate_and_quarantine.py · Next: incremental_and_idempotent.py

Validated records still need work before they're useful: the same transaction may
appear twice (a resent export), amounts are in four currencies but reports need one,
and the warehouse wants rows in batches, not one at a time.

This lesson writes each step as a small **generator stage**: a function that takes an
iterable of records and yields records. Stages snap together like pipes::

    records ─► dedupe ─► convert_currency ─► categorise ─► chunked(500) ─► load
                (each stage pulls one record at a time from the one before it)

Because every stage is a plain function of its input, each can be tested alone with a
three-item list, and the whole chain still streams in constant memory.

What you will learn
-------------------
- The **stage** shape, ``Iterable[T] -> Iterator[U]``, and composing stages with a
  ``pipeline(source, *stages)`` helper (``functools.reduce``).
- **Deduplication** by a key, "first wins" with a ``seen`` set, and why the set's memory
  grows with the number of *unique keys*, not the number of records.
- **Enrichment** from a lookup table (exchange rates, categories by merchant), and what to
  do when the lookup has no entry: fail, flag, or fall back. Never silently guess.
- **Batching** with ``chunked(iterable, size)`` (``itertools.batched`` exists from 3.12).
- **Aggregation** at the end of a stream: totals per category with ``defaultdict``, and
  ``itertools.groupby``'s catch: it only groups *consecutive* equal keys.
- Making a transform **deterministic**: same input, same output, every time. That's what
  makes re-runs safe (lesson 4).

Key concepts
------------
transformation · enrichment · lookup table · deduplication · batching · aggregation ·
generator pipeline · composition · determinism

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 05_design_patterns (Strategy, Chain).
- Nothing extra to install: standard library plus pydantic.

How to run
----------
::

    python src/lpe/modules/09_data_ingestion_pipeline/src/transform_and_enrich.py

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k transform_and_enrich

Try it yourself
---------------
1. Add a ``last_wins`` option to ``dedupe``. Why does "last wins" need to see the whole
   input before yielding anything (and so can't stream)?
2. Add a ``drop_test_customers`` stage that removes customer IDs starting with ``TEST-``.
   Where in the chain should it go, and why does placement matter for performance?
3. Use ``itertools.groupby`` to total amounts per currency *without* sorting first. Why
   is the result wrong?

Further reading
---------------
- David Beazley, "Generator Tricks for Systems Programmers":
  https://www.dabeaz.com/generators/
- itertools recipes (batched, unique_everseen): https://docs.python.org/3/library/itertools.html#itertools-recipes
- functools.reduce: https://docs.python.org/3/library/functools.html#functools.reduce
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from functools import reduce
from typing import Any, TypeVar

T = TypeVar("T")
K = TypeVar("K", bound=Hashable)

Stage = Callable[[Iterable[Any]], Iterator[Any]]

# ======================================================================================
# The record flowing through the stages (a plain frozen dataclass: fast and hashable)
# ======================================================================================


@dataclass(frozen=True)
class Txn:
    transaction_id: str
    customer_id: str
    merchant: str
    amount: Decimal
    currency: str
    booked_on: date
    amount_eur: Decimal | None = None
    category: str | None = None
    flags: tuple[str, ...] = ()


# ======================================================================================
# Composition
# ======================================================================================


def pipeline(source: Iterable[Any], *stages: Stage) -> Iterator[Any]:
    """pipeline(src, a, b, c) == c(b(a(src))). Nothing runs until the result is iterated."""
    return iter(reduce(lambda stream, stage: stage(stream), stages, source))


# ======================================================================================
# Stages
# ======================================================================================


@dataclass
class StageStats:
    """Stages report what they did; the run report (lesson 6) collects these."""

    counts: defaultdict[str, int] = field(default_factory=lambda: defaultdict(int))


def dedupe(
    key: Callable[[T], K], stats: StageStats | None = None
) -> Callable[[Iterable[T]], Iterator[T]]:
    """First occurrence wins. Memory: one entry per UNIQUE key seen."""

    def stage(records: Iterable[T]) -> Iterator[T]:
        seen: set[K] = set()
        for record in records:
            k = key(record)
            if k in seen:
                if stats:
                    stats.counts["duplicates_dropped"] += 1
                continue
            seen.add(k)
            yield record

    return stage


def convert_currency(
    rates_to_eur: Mapping[str, Decimal], stats: StageStats | None = None
) -> Callable[[Iterable[Txn]], Iterator[Txn]]:
    """Enrich with ``amount_eur``. No rate? Keep the record, flag it, leave amount_eur None:
    a wrong number would be worse than a missing one."""

    def stage(records: Iterable[Txn]) -> Iterator[Txn]:
        for txn in records:
            rate = rates_to_eur.get(txn.currency)
            if rate is None:
                if stats:
                    stats.counts["missing_rate"] += 1
                yield replace(txn, flags=(*txn.flags, f"no_rate:{txn.currency}"))
                continue
            converted = (txn.amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
            yield replace(txn, amount_eur=converted)

    return stage


def categorise(
    rules: Mapping[str, str], default: str = "other", stats: StageStats | None = None
) -> Callable[[Iterable[Txn]], Iterator[Txn]]:
    """Look up a category by merchant keyword (case-insensitive, first matching rule wins)."""
    lowered = [(keyword.lower(), category) for keyword, category in rules.items()]

    def stage(records: Iterable[Txn]) -> Iterator[Txn]:
        for txn in records:
            merchant = txn.merchant.lower()
            category = next((cat for kw, cat in lowered if kw in merchant), default)
            if stats:
                stats.counts[f"category:{category}"] += 1
            yield replace(txn, category=category)

    return stage


def chunked(iterable: Iterable[T], size: int) -> Iterator[list[T]]:
    """[1..7] with size 3 -> [1,2,3] [4,5,6] [7]. Equivalent to itertools.batched (3.12+)."""
    if size < 1:
        raise ValueError("size must be at least 1")
    iterator = iter(iterable)
    while batch := list(itertools.islice(iterator, size)):
        yield batch


# ======================================================================================
# Aggregation: the end of a stream
# ======================================================================================


def totals_by(records: Iterable[Txn], key: Callable[[Txn], str]) -> dict[str, Decimal]:
    """One pass, any order. (``itertools.groupby`` would need the input sorted by key.)"""
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    for txn in records:
        if txn.amount_eur is not None:
            totals[key(txn)] += txn.amount_eur
    return dict(sorted(totals.items()))


# ======================================================================================
# Demo
# ======================================================================================

RATES_TO_EUR = {"EUR": Decimal("1"), "USD": Decimal("0.92"), "GBP": Decimal("1.17")}
CATEGORY_RULES = {
    "coffee": "food & drink",
    "bakery": "food & drink",
    "rail": "travel",
    "air": "travel",
    "cloud": "software",
}


def sample_transactions() -> list[Txn]:
    day = date(2026, 11, 30)
    rows = [
        ("T-1", "C1", "Corner Coffee", "3.50", "EUR"),
        ("T-2", "C1", "City Rail", "24.00", "GBP"),
        ("T-3", "C2", "Acme Cloud Inc", "120.00", "USD"),
        ("T-2", "C1", "City Rail", "24.00", "GBP"),  # duplicate (re-sent export)
        ("T-4", "C3", "Bakery Blanc", "6.20", "EUR"),
        ("T-5", "C3", "Tokyo Ramen", "1500", "JPY"),  # no exchange rate
        ("T-6", "C2", "Fly Air", "310.00", "EUR"),
    ]
    return [Txn(t, c, m, Decimal(a), cur, day) for t, c, m, a, cur in rows]


def main() -> None:
    stats = StageStats()
    stream = pipeline(
        sample_transactions(),
        dedupe(lambda t: t.transaction_id, stats),
        convert_currency(RATES_TO_EUR, stats),
        categorise(CATEGORY_RULES, stats=stats),
    )
    enriched = list(stream)
    for txn in enriched:
        eur = f"{txn.amount_eur} EUR" if txn.amount_eur is not None else "   ?    "
        print(
            f"{txn.transaction_id} {txn.merchant:15} {txn.amount:>8} {txn.currency} -> {eur:>11} {txn.category:13} {list(txn.flags) or ''}"
        )
    print("\nstage counts:", dict(stats.counts))
    print("EUR totals by category:", totals_by(enriched, lambda t: t.category or "?"))
    print("batches of 4:", [[t.transaction_id for t in batch] for batch in chunked(enriched, 4)])

    unsorted = [("EUR", 1), ("USD", 2), ("EUR", 3)]
    print(
        "groupby without sorting:",
        [(k, sum(v for _, v in g)) for k, g in itertools.groupby(unsorted, key=lambda p: p[0])],
    )


if __name__ == "__main__":
    main()
