"""
Lesson 5 — Cache-Aside and Invalidation: A Shared Cache in Front of a Database
===============================================================================

Module 10_storage_caching · Lesson 5 of 6 · Previous: caching_basics.py · Next: storage_in_practice.py

Lesson 4's caches lived inside one process. Real services run several processes on
several machines, so they share one cache server, usually **Redis** or **Memcached**.
That changes things: values cross a network (so they must be **serialized**), and data
can change on another machine (so the cache must be **invalidated**).

The most common pattern is **cache-aside** (also called lazy loading)::

    read:   cache.get(key) ─ hit ──► return it
                │ miss
                ▼
            db.load() ──► cache.set(key, value, ttl) ──► return it

    write:  db.save()  ──► cache.delete(key)        (the next read reloads fresh data)

This lesson uses ``FakeRedis``, an in-memory stand-in with Redis's shape (bytes values,
``set(key, value, ex=ttl)``, ``delete``), so it runs anywhere. Swapping in the real
``redis`` client would not change the rest of the code.

What you will learn
-------------------
- A small ``Cache`` Protocol with a bytes interface, and a JSON layer on top (``Decimal``
  becomes a string, then back to ``Decimal``).
- Cache-aside reads, with hit/miss counters you can test.
- **Invalidation on write**: why *delete* the key rather than update it, and why the
  database write must come *first*.
- What goes wrong without invalidation: stale reads until the TTL runs out.
- **Negative caching**: remembering "this product doesn't exist" (briefly), so repeated
  lookups of a missing ID don't all hit the database.
- **TTL jitter**: spreading expiry times so thousands of keys don't expire together.
- **Stampede protection**: when a popular key expires, 20 concurrent requests would all
  query the database. A per-key lock lets one load while the others wait for its result.
- **Namespace versioning**: bump one number to invalidate a whole group of keys.

Key concepts
------------
distributed cache · cache-aside · serialization · invalidation · stale data · negative
caching · TTL jitter · thundering herd / cache stampede · per-key locking · key versioning

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 06_asyncio_concurrency/threads_and_processes.py
  (threads, locks).
- Nothing to install: ``FakeRedis`` stands in for a Redis server.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/cache_aside_and_invalidation.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k cache_aside

Try it yourself
---------------
1. Change ``update_price`` to *set* the new value in the cache instead of deleting the
   key ("write-through"). Can you build a timeline with two concurrent writers where the
   cache ends up holding the OLDER price? (That's why delete is the safer default.)
2. Swap the order in ``update_price``: delete the key first, then write the database.
   Find a timeline where a concurrent reader puts the old value back in the cache.
3. Install Redis and ``pip install redis``, then pass ``redis.Redis()`` instead of
   ``FakeRedis()``. Which methods did you need to change? (Ideally: none.)

Further reading
---------------
- AWS, "Caching strategies" (lazy loading vs write-through):
  https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/Strategies.html
- Redis, "Caching" patterns: https://redis.io/docs/latest/develop/use/patterns/
- Facebook, "Scaling Memcache at Facebook" (leases, thundering herds):
  https://www.usenix.org/system/files/conference/nsdi13/nsdi13-final170_update.pdf
- Cache stampede: https://en.wikipedia.org/wiki/Cache_stampede
"""

from __future__ import annotations

import json
import random
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

Clock = Callable[[], float]

# ======================================================================================
# The cache: a Redis-shaped interface, and an in-memory fake
# ======================================================================================


class Cache(Protocol):
    def get(self, key: str) -> bytes | None: ...
    def set(self, key: str, value: bytes, ex: float | None = None) -> None: ...
    def delete(self, key: str) -> None: ...


@dataclass
class FakeRedis:
    """Bytes in, bytes out, optional expiry in seconds: like ``redis.Redis``."""

    clock: Clock = time.monotonic
    _data: dict[str, tuple[bytes, float | None]] = field(default_factory=dict)
    ops: Counter[str] = field(default_factory=Counter)
    _lock: threading.Lock = field(
        default_factory=threading.Lock
    )  # a real server serializes commands

    def get(self, key: str) -> bytes | None:
        with self._lock:
            self.ops["get"] += 1
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at is not None and self.clock() >= expires_at:
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: bytes, ex: float | None = None) -> None:
        with self._lock:
            self.ops["set"] += 1
            self._data[key] = (value, None if ex is None else self.clock() + ex)

    def delete(self, key: str) -> None:
        with self._lock:
            self.ops["delete"] += 1
            self._data.pop(key, None)

    def ttl(self, key: str) -> float | None:
        entry = self._data.get(key)
        return None if entry is None or entry[1] is None else entry[1] - self.clock()


# ======================================================================================
# The database (slow, and counts its queries)
# ======================================================================================


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price: Decimal

    def to_json(self) -> bytes:
        return json.dumps({"sku": self.sku, "name": self.name, "price": str(self.price)}).encode()

    @classmethod
    def from_json(cls, raw: bytes) -> Product:
        data = json.loads(raw)
        return cls(data["sku"], data["name"], Decimal(data["price"]))  # str -> Decimal: exact


@dataclass
class ProductDatabase:
    products: dict[str, Product] = field(default_factory=dict)
    latency: float = 0.0
    queries: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def load(self, sku: str) -> Product | None:
        with self._lock:
            self.queries += 1
        time.sleep(self.latency)
        return self.products.get(sku)

    def save(self, product: Product) -> None:
        self.products[product.sku] = product


# ======================================================================================
# Cache-aside, with invalidation, negative caching, jitter, and stampede protection
# ======================================================================================

MISSING = b'{"__missing__": true}'  # a marker for "we checked: it doesn't exist"


@dataclass
class ProductCatalog:
    db: ProductDatabase
    cache: Cache
    ttl: float = 300.0
    missing_ttl: float = 30.0  # short: a product created later should appear soon
    jitter: float = 0.1  # +/-10% on every TTL
    namespace_version: int = 1
    protect_stampede: bool = True
    rng: random.Random = field(default_factory=random.Random)
    stats: Counter[str] = field(default_factory=Counter)
    _locks: dict[str, threading.Lock] = field(default_factory=dict)
    _locks_guard: threading.Lock = field(default_factory=threading.Lock)

    def key(self, sku: str) -> str:
        return f"catalog:v{self.namespace_version}:product:{sku}"

    def _ttl(self, base: float) -> float:
        return base * self.rng.uniform(1 - self.jitter, 1 + self.jitter)

    def _lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def get(self, sku: str) -> Product | None:
        key = self.key(sku)
        cached = self.cache.get(key)
        if cached is not None:
            self.stats["hit"] += 1
            return None if cached == MISSING else Product.from_json(cached)
        if not self.protect_stampede:
            return self._load_and_fill(sku, key)
        with self._lock_for(key):  # only one thread per key loads; the rest wait here...
            cached = self.cache.get(key)  # ...and then find the value the first one stored
            if cached is not None:
                self.stats["hit_after_wait"] += 1
                return None if cached == MISSING else Product.from_json(cached)
            return self._load_and_fill(sku, key)

    def _load_and_fill(self, sku: str, key: str) -> Product | None:
        self.stats["miss"] += 1
        product = self.db.load(sku)
        if product is None:
            self.cache.set(key, MISSING, ex=self._ttl(self.missing_ttl))
        else:
            self.cache.set(key, product.to_json(), ex=self._ttl(self.ttl))
        return product

    def update_price(self, sku: str, price: Decimal, invalidate: bool = True) -> None:
        product = self.db.load(sku)
        if product is None:
            raise KeyError(sku)
        self.db.save(Product(product.sku, product.name, price))  # 1. the source of truth first
        if invalidate:
            self.cache.delete(self.key(sku))  # 2. then drop the cached copy

    def invalidate_all(self) -> None:
        """Every key includes the version, so bumping it makes all old keys unreachable
        (they expire on their own). No need to find and delete them one by one."""
        self.namespace_version += 1


def stampede(catalog: ProductCatalog, sku: str, threads: int = 20) -> int:
    """``threads`` requests for the same cold key at the same instant. Returns DB queries."""
    before = catalog.db.queries
    barrier = threading.Barrier(threads)

    def request() -> Product | None:
        barrier.wait()  # release all threads together
        return catalog.get(sku)

    with ThreadPoolExecutor(max_workers=threads) as pool:
        list(pool.map(lambda _: request(), range(threads)))
    return catalog.db.queries - before


def sample_catalog(cache: FakeRedis | None = None, **kwargs: Any) -> ProductCatalog:
    db = ProductDatabase(
        {
            "MUG": Product("MUG", "Mug", Decimal("8.50")),
            "TEE": Product("TEE", "T-shirt", Decimal("19.99")),
        }
    )
    return ProductCatalog(db, cache or FakeRedis(), rng=random.Random(42), **kwargs)


def main() -> None:
    redis = FakeRedis()
    catalog = sample_catalog(redis)
    print("— cache-aside reads —")
    for _ in range(3):
        catalog.get("MUG")
    print(f"  3 reads of MUG -> db queries: {catalog.db.queries}, stats: {dict(catalog.stats)}")
    raw = catalog.cache.get(catalog.key("MUG"))
    print(f"  stored as bytes: {raw!r}")

    print("\n— invalidation on write —")
    catalog.update_price("MUG", Decimal("9.00"))
    print(f"  after update_price: {catalog.get('MUG')}")

    stale = sample_catalog()
    stale.get("MUG")
    stale.update_price("MUG", Decimal("9.00"), invalidate=False)
    cached = stale.get("MUG")
    print(
        f"  without invalidation: {cached.price if cached else None}  (stale until the TTL runs out)"
    )

    print("\n— negative caching —")
    before = catalog.db.queries
    for _ in range(5):
        catalog.get("NOPE")
    print(f"  5 lookups of a missing SKU -> {catalog.db.queries - before} db query")

    print("\n— TTL jitter —")
    ttls = []
    for sku in ("A", "B", "C", "D"):
        catalog.db.save(Product(sku, sku, Decimal("1.00")))
        catalog.get(sku)
        ttl = redis.ttl(catalog.key(sku))  # ttl() is a FakeRedis extra, not part of Cache
        ttls.append(round(ttl or 0))
    print(f"  TTLs for 4 keys cached at the same moment: {ttls} (not all 300)")

    print("\n— stampede: 20 concurrent requests for an expired key —")
    for protect in (False, True):
        demo = sample_catalog(protect_stampede=protect)
        demo.db.latency = 0.02
        print(f"  protect_stampede={protect!s:5} -> db queries: {stampede(demo, 'TEE')}")

    print("\n— namespace versioning —")
    catalog.get("TEE")
    old_key = catalog.key("TEE")
    catalog.invalidate_all()
    print(f"  {old_key} -> {catalog.key('TEE')}; next read is a miss: ", end="")
    misses = catalog.stats["miss"]
    catalog.get("TEE")
    print(catalog.stats["miss"] == misses + 1)


if __name__ == "__main__":
    main()
