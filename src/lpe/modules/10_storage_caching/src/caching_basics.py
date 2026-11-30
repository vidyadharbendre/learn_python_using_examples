"""
Lesson 4 — Caching Basics: lru_cache, TTL, LRU, and Choosing Cache Keys
=======================================================================

Module 10_storage_caching · Lesson 4 of 6 · Previous: schema_migrations.py · Next: cache_aside_and_invalidation.py

A **cache** keeps the result of an expensive operation (a slow query, an API call, a
heavy calculation) so the next request for the same thing is nearly free. Caching is
one of the most effective performance tools, and one of the easiest to get subtly
wrong: "There are only two hard things in Computer Science: cache invalidation and
naming things." (Phil Karlton)

This lesson covers caches inside one process. Lesson 5 covers a shared cache (like Redis)
in front of a database.

What you will learn
-------------------
- ``functools.lru_cache`` / ``functools.cache``: memoize a pure function, read hit/miss
  statistics with ``cache_info()``, and reset with ``cache_clear()``.
- The ``lru_cache`` pitfalls: arguments must be hashable, cached *mutable* results can be
  changed by callers, decorating a *method* keeps every ``self`` alive, and nothing
  ever expires.
- A **TTL cache** (time to live) with an injected clock, so tests control time.
- An **LRU cache** with a size limit, built on ``OrderedDict``: when full, evict the
  least recently used entry.
- **Cache keys**: include *everything* that changes the result (user, language,
  version), normalise equivalent inputs, and keep keys short and readable.
- Measuring with a hit ratio: a cache you don't measure is a guess.

Key concepts
------------
memoization · hit / miss · hit ratio · TTL · eviction · LRU · bounded memory ·
cache key · staleness · pure function

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 05_design_patterns/decorators_and_proxies.py.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/caching_basics.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k caching_basics

Try it yourself
---------------
1. Add ``cache_info()`` to ``TTLCache`` returning hits, misses, and current size, like
   ``lru_cache`` does.
2. Combine both ideas: an ``LRUCache`` whose entries also expire after a TTL.
3. ``exchange_rate("usd", "EUR")`` and ``exchange_rate("USD", "eur")`` are the same
   question. Make them share one cache entry. Where should the normalising happen?

Further reading
---------------
- functools.lru_cache: https://docs.python.org/3/library/functools.html#functools.lru_cache
- Python FAQ, "How do I cache method calls?":
  https://docs.python.org/3/faq/programming.html#how-do-i-cache-method-calls
- collections.OrderedDict (move_to_end, popitem):
  https://docs.python.org/3/library/collections.html#collections.OrderedDict
- Cache replacement policies: https://en.wikipedia.org/wiki/Cache_replacement_policies
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from functools import cache, lru_cache
from typing import Generic, TypeVar

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")

# ======================================================================================
# 1. functools.lru_cache for pure functions
# ======================================================================================

CALLS: list[str] = []  # lets the demo and tests see when the real work runs


@lru_cache(maxsize=128)
def shipping_zone(country: str, postcode_prefix: str) -> str:
    """Pure: same inputs, same output, no side effects. The ideal thing to cache."""
    CALLS.append(f"{country}-{postcode_prefix}")
    time.sleep(0.01)  # pretend this is slow
    if country != "DE":
        return "international"
    return "north" if postcode_prefix < "5" else "south"


@cache
def tags_for(product: str) -> list[str]:
    """DANGER: returns a mutable list. Every caller gets the SAME list object."""
    return ["new", product]


def safe_tags_for(product: str) -> tuple[str, ...]:
    """Fix: cache an immutable value (a tuple), so callers can't change the cached copy."""
    return _safe_tags(product)


@cache
def _safe_tags(product: str) -> tuple[str, ...]:
    return ("new", product)


# ======================================================================================
# 2. A TTL cache: entries expire after `ttl` seconds
# ======================================================================================


@dataclass
class TTLCache(Generic[K, V]):
    ttl: float
    clock: Callable[[], float] = time.monotonic  # injected, so tests can move time
    _entries: dict[K, tuple[float, V]] = field(default_factory=dict)
    hits: int = 0
    misses: int = 0

    def get(self, key: K) -> V | None:
        """None means "miss", so this cache can't store None itself (lesson 5 handles that)."""
        entry = self._entries.get(key)
        if entry is None or self.clock() >= entry[0]:
            self._entries.pop(key, None)  # expired entries are removed when touched
            self.misses += 1
            return None
        self.hits += 1
        return entry[1]

    def set(self, key: K, value: V) -> None:
        self._entries[key] = (self.clock() + self.ttl, value)

    def get_or_load(self, key: K, loader: Callable[[], V]) -> V:
        value = self.get(key)
        if value is None:
            value = loader()
            self.set(key, value)
        return value

    @property
    def hit_ratio(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


# ======================================================================================
# 3. An LRU cache with a size limit
# ======================================================================================


class LRUCache(Generic[K, V]):
    """At most ``maxsize`` entries; when full, the least recently USED entry goes."""

    def __init__(self, maxsize: int) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be at least 1")
        self.maxsize = maxsize
        self._data: OrderedDict[K, V] = OrderedDict()  # order = recency, oldest first
        self.evictions: list[K] = []

    def get(self, key: K) -> V | None:
        if key not in self._data:
            return None
        self._data.move_to_end(key)  # just used: now the most recent
        return self._data[key]

    def set(self, key: K, value: V) -> None:
        self._data[key] = value
        self._data.move_to_end(key)
        if len(self._data) > self.maxsize:
            evicted, _ = self._data.popitem(last=False)  # the oldest
            self.evictions.append(evicted)

    def keys(self) -> list[K]:
        return list(self._data)


# ======================================================================================
# 4. Cache keys
# ======================================================================================


def price_cache_key(sku: str, currency: str, customer_tier: str, catalogue_version: int) -> str:
    """Everything that changes the answer is in the key, normalised, readable, versioned.

    Forgetting ``customer_tier`` here would show one customer's discounted price to
    everybody else, a real and common bug.
    """
    return f"price:v{catalogue_version}:{sku.strip().upper()}:{currency.upper()}:{customer_tier.lower()}"


def main() -> None:
    print("— lru_cache —")
    CALLS.clear()
    shipping_zone.cache_clear()
    start = time.perf_counter()
    zones = [
        shipping_zone(c, p)
        for c, p in [("DE", "1"), ("DE", "8"), ("DE", "1"), ("FR", "7"), ("DE", "1")]
    ]
    print(f"  zones: {zones} in {time.perf_counter() - start:.3f}s")
    print(f"  real calls: {CALLS} | {shipping_zone.cache_info()}")

    shared = tags_for("mug")
    shared.append("SALE")  # a caller "only modifying its own copy"...
    print(f"  mutable cached result after one caller changed it: {tags_for('mug')}")
    print(f"  immutable alternative: {safe_tags_for('mug')}")

    print("\n— TTL cache (fake clock) —")
    now = [0.0]
    ttl: TTLCache[str, float] = TTLCache(ttl=60, clock=lambda: now[0])
    loads: list[str] = []

    def load_rate() -> float:
        loads.append("EUR/USD")
        return 1.08

    for t in (0, 30, 59, 60, 61):
        now[0] = t
        ttl.get_or_load("EUR/USD", load_rate)
    print(f"  5 reads at t=0,30,59,60,61 -> {len(loads)} loads; hit ratio {ttl.hit_ratio:.0%}")

    print("\n— LRU cache (maxsize 3) —")
    lru: LRUCache[str, int] = LRUCache(maxsize=3)
    for key in ("a", "b", "c"):
        lru.set(key, ord(key))
    lru.get("a")  # 'a' is now recently used
    lru.set("d", ord("d"))  # full: evicts the least recently used, which is 'b'
    print(f"  keys (oldest first): {lru.keys()} | evicted: {lru.evictions}")

    print("\n— cache keys —")
    print("  ", price_cache_key(" mug-0001 ", "eur", "GOLD", catalogue_version=7))


if __name__ == "__main__":
    main()
