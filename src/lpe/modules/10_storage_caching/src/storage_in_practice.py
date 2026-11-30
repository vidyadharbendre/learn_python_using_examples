"""
Lesson 6 — Storage in Practice: A Cached Product Catalogue Service
==================================================================

Module 10_storage_caching · Lesson 6 of 6 · Previous: cache_aside_and_invalidation.py · Next module: 11_observability

An online shop's product pages are read thousands of times for every price change. This
lesson builds the catalogue behind them, combining the module:

======================================  =================================================
Need                                    How (lesson)
======================================  =================================================
The schema evolves without data loss    numbered migrations + ``user_version`` (3)
Prices are exact                        integer cents in SQLite, ``Decimal`` in Python (1)
Bad data is refused by the database     ``CHECK``, ``UNIQUE``, ``NOT NULL`` (1)
Two editors can't silently overwrite    ``version`` column, optimistic locking (2)
Business code has no SQL in it          repository + unit of work (2)
Reads are fast                          cache-aside with TTLs (4, 5)
Readers never see stale prices          invalidate **after** the commit succeeds (5)
Category pages are cached too           a per-category version number in the key (5)
You can prove the cache works           count real SQL queries with ``set_trace_callback``
======================================  =================================================

What you will learn
-------------------
- Why invalidation belongs **after** ``COMMIT``: invalidate earlier and a concurrent reader
  can put the old, still-committed value straight back into the cache.
- Caching **lists** (category pages) without tracking every key: each category has a
  version counter in the cache, and its list keys include it.
- Counting the queries the database actually ran, so tests can assert "the second read
  didn't touch the database" instead of trusting it.
- A file-backed database that survives a restart: reopening runs no migrations.

Key concepts
------------
read-heavy workload · cache-aside · invalidate after commit · list caching ·
generational keys · optimistic locking · migrations at startup · query counting

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5 (each idea here is explained there in full).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/storage_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k storage_in_practice

Try it yourself
---------------
1. Add ``search(text)``. Should its results be cached? With what TTL, and how would
   you invalidate them?
2. Move ``update_price``'s cache invalidation *inside* the transaction, before the
   commit. Write a test with a reader that runs between the delete and the commit
   (hint: a ``before_commit`` hook) and watch it re-cache the old price.
3. Add migration 3: a ``discount_percent`` column with ``CHECK (discount_percent BETWEEN 0 AND 90)``.
   How does the cached JSON need to change, and what happens to entries cached before?

Further reading
---------------
- sqlite3 ``set_trace_callback``: https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_trace_callback
- "Cache invalidation is hard" (and generational keys): https://martinfowler.com/bliki/TwoHardThings.html
- Percival & Gregory, *Architecture Patterns with Python*: https://www.cosmicpython.com/
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

Clock = Callable[[], float]

# ======================================================================================
# Domain
# ======================================================================================


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    price: Decimal
    version: int = 1


class CatalogError(Exception):
    pass


class NotFound(CatalogError):
    pass


class StaleWrite(CatalogError):
    """The product changed since it was read (optimistic locking)."""


def to_cents(price: Decimal) -> int:
    if price != price.quantize(Decimal("0.01")):
        raise CatalogError(f"{price} has more than 2 decimal places")
    return int(price * 100)


def from_cents(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


# ======================================================================================
# Database: migrations and connection
# ======================================================================================

MIGRATIONS = (
    """CREATE TABLE products (
        sku         TEXT PRIMARY KEY,
        name        TEXT NOT NULL CHECK (length(name) > 0),
        price_cents INTEGER NOT NULL CHECK (price_cents >= 0)
    )""",
    """ALTER TABLE products ADD COLUMN category TEXT NOT NULL DEFAULT 'uncategorised'""",
    """ALTER TABLE products ADD COLUMN version INTEGER NOT NULL DEFAULT 1""",
    """CREATE INDEX idx_products_category ON products(category)""",
)


def open_database(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, sql in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.execute("BEGIN")
        conn.execute(sql)
        conn.execute(f"PRAGMA user_version = {number}")
        conn.execute("COMMIT")
    return conn


def _row_to_product(row: sqlite3.Row) -> Product:
    return Product(
        row["sku"], row["name"], row["category"], from_cents(row["price_cents"]), row["version"]
    )


# ======================================================================================
# A small TTL cache with a Redis-like bytes interface (lesson 5, condensed)
# ======================================================================================


@dataclass
class TTLStore:
    clock: Clock = time.monotonic
    _data: dict[str, tuple[bytes, float]] = field(default_factory=dict)

    def get(self, key: str) -> bytes | None:
        entry = self._data.get(key)
        if entry is None or self.clock() >= entry[1]:
            self._data.pop(key, None)
            return None
        return entry[0]

    def set(self, key: str, value: bytes, ex: float) -> None:
        self._data[key] = (value, self.clock() + ex)

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def incr(self, key: str) -> int:
        """Like Redis INCR: used for per-category version numbers (no expiry)."""
        value = int((self.get(key) or b"0").decode()) + 1
        self._data[key] = (str(value).encode(), float("inf"))
        return value


def encode(product: Product) -> bytes:
    return json.dumps(
        {
            "sku": product.sku,
            "name": product.name,
            "category": product.category,
            "price": str(product.price),
            "version": product.version,
        }
    ).encode()


def decode(raw: bytes) -> Product:
    d = json.loads(raw)
    return Product(d["sku"], d["name"], d["category"], Decimal(d["price"]), d["version"])


# ======================================================================================
# The service
# ======================================================================================


class CatalogService:
    def __init__(self, conn: sqlite3.Connection, cache: TTLStore, ttl: float = 300.0) -> None:
        self._conn = conn
        self._cache = cache
        self._ttl = ttl
        self.stats: Counter[str] = Counter()
        conn.set_trace_callback(self._count_sql)  # called with every statement SQLite runs

    def _count_sql(self, statement: str) -> None:
        self.stats[
            "sql_select" if statement.lstrip().upper().startswith("SELECT") else "sql_other"
        ] += 1

    # --- keys -------------------------------------------------------------------------

    @staticmethod
    def _product_key(sku: str) -> str:
        return f"catalog:product:{sku}"

    def _category_key(self, category: str) -> str:
        generation = int((self._cache.get(f"catalog:category_gen:{category}") or b"0").decode())
        return f"catalog:category:{category}:gen{generation}"

    # --- reads (cache-aside) ----------------------------------------------------------

    def get(self, sku: str) -> Product:
        cached = self._cache.get(self._product_key(sku))
        if cached is not None:
            self.stats["cache_hit"] += 1
            return decode(cached)
        self.stats["cache_miss"] += 1
        row = self._conn.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
        if row is None:
            raise NotFound(sku)
        product = _row_to_product(row)
        self._cache.set(self._product_key(sku), encode(product), ex=self._ttl)
        return product

    def in_category(self, category: str) -> list[Product]:
        key = self._category_key(category)
        cached = self._cache.get(key)
        if cached is not None:
            self.stats["cache_hit"] += 1
            return [decode(item.encode()) for item in json.loads(cached)]
        self.stats["cache_miss"] += 1
        rows = self._conn.execute(
            "SELECT * FROM products WHERE category = ? ORDER BY name", (category,)
        ).fetchall()
        products = [_row_to_product(r) for r in rows]
        self._cache.set(
            key, json.dumps([encode(p).decode() for p in products]).encode(), ex=self._ttl
        )
        return products

    # --- writes: transaction first, invalidation after the commit -------------------------

    def _invalidate(self, product: Product) -> None:
        self._cache.delete(self._product_key(product.sku))
        self._cache.incr(
            f"catalog:category_gen:{product.category}"
        )  # all list keys for it are now unreachable

    def add(self, product: Product) -> None:
        try:
            self._conn.execute("BEGIN")
            self._conn.execute(
                "INSERT INTO products (sku, name, category, price_cents, version) VALUES (?, ?, ?, ?, 1)",
                (product.sku, product.name, product.category, to_cents(product.price)),
            )
            self._conn.execute("COMMIT")
        except (sqlite3.Error, CatalogError) as err:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise CatalogError(f"cannot add {product.sku}: {err}") from err
        self._invalidate(product)

    def update_price(self, product: Product, new_price: Decimal) -> Product:
        """``product`` is the version the editor saw. If it changed since, refuse."""
        self._conn.execute("BEGIN")
        try:
            cursor = self._conn.execute(
                "UPDATE products SET price_cents = ?, version = version + 1 WHERE sku = ? AND version = ?",
                (to_cents(new_price), product.sku, product.version),
            )
            if cursor.rowcount == 0:
                raise StaleWrite(f"{product.sku} was changed by someone else; reload and retry")
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        updated = replace(product, price=new_price, version=product.version + 1)
        self._invalidate(updated)  # AFTER the commit: no reader can re-cache the old price
        return updated


def seed(service: CatalogService) -> None:
    for sku, name, category, price in [
        ("MUG-1", "Mug", "kitchen", "8.50"),
        ("PAN-1", "Pan", "kitchen", "24.00"),
        ("TEE-1", "T-shirt", "clothing", "19.99"),
    ]:
        service.add(Product(sku, name, category, Decimal(price)))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "catalog.db"
        conn = open_database(db_path)
        print(
            "schema version after first start:", conn.execute("PRAGMA user_version").fetchone()[0]
        )
        service = CatalogService(conn, TTLStore())
        seed(service)
        service.stats.clear()

        for _ in range(3):
            service.get("MUG-1")
        print(
            f"3 reads of MUG-1: {service.stats['sql_select']} SELECT(s), stats {dict(service.stats)}"
        )
        names = [p.name for p in service.in_category("kitchen")]
        service.in_category("kitchen")
        print(f"kitchen (twice): {names}, SELECTs so far: {service.stats['sql_select']}")

        editor_a = service.get("MUG-1")
        editor_b = service.get("MUG-1")  # two editors open the same product
        updated = service.update_price(editor_a, Decimal("9.25"))
        print(f"editor A saved: {updated.price} (version {updated.version})")
        try:
            service.update_price(editor_b, Decimal("7.00"))
        except StaleWrite as err:
            print("editor B:", err)
        print(
            f"read after update: {service.get('MUG-1').price} | kitchen now: {[str(p.price) for p in service.in_category('kitchen')]}"
        )

        for bad in (
            Product("MUG-1", "Dup", "kitchen", Decimal("1")),
            Product("X-1", "", "kitchen", Decimal("1")),
            Product("X-2", "Odd", "kitchen", Decimal("1.999")),
        ):
            try:
                service.add(bad)
            except CatalogError as err:
                print("rejected:", err)
        conn.close()

        reopened = open_database(db_path)  # a "restart": data is kept, no migrations re-run
        print(
            "after restart: version",
            reopened.execute("PRAGMA user_version").fetchone()[0],
            "| products:",
            reopened.execute("SELECT count(*) FROM products").fetchone()[0],
        )
        reopened.close()


if __name__ == "__main__":
    main()
