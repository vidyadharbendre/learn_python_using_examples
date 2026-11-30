"""
Lesson 1 — SQLite Essentials: Transactions, Constraints, Money, and Indexes
===========================================================================

Module 10_storage_caching · Lesson 1 of 6 · Previous module: 09_data_ingestion_pipeline · Next: repository_and_unit_of_work.py

A database is not just a place to put rows. It is a second line of defence for your
data's correctness: it can refuse a negative price, a duplicate SKU, or an order for a
customer that doesn't exist, even if application code has a bug. It also decides how
fast your queries are.

This lesson uses **SQLite**, which ships with Python (``import sqlite3``): a complete
SQL database in a single file, with no server to run. The same ideas apply to
PostgreSQL and MySQL.

What you will learn
-------------------
- **Explicit transactions**: ``isolation_level=None`` plus a small ``transaction()``
  context manager (``BEGIN`` / ``COMMIT`` / ``ROLLBACK``), so you always know where a
  transaction starts and ends. (Python's legacy default opens transactions implicitly.)
- **Parameterized queries** and what an f-string query lets an attacker do (SQL injection).
- **Constraints** that make the database reject bad data: ``NOT NULL``, ``UNIQUE``,
  ``CHECK``, and ``FOREIGN KEY``, which SQLite only enforces after
  ``PRAGMA foreign_keys = ON``.
- **Money as integer cents**: why ``0.1 + 0.2 != 0.3`` in floats, and converting cents to
  ``Decimal`` at the edges.
- **Timestamps** as ISO-8601 UTC text (sortable, unambiguous).
- **Indexes**: ``EXPLAIN QUERY PLAN`` shows ``SCAN`` (read every row) turning into
  ``SEARCH ... USING INDEX`` (jump straight to the rows), and what indexes cost on writes.

Key concepts
------------
transaction · atomicity · autocommit · parameterized query · SQL injection · constraints ·
foreign keys · integer cents · ISO-8601 · index · query plan

Prerequisites
-------------
- Python 3.11 or newer. Basic SQL (``CREATE TABLE``, ``INSERT``, ``SELECT``, ``JOIN``).
- 09_data_ingestion_pipeline/incremental_and_idempotent.py (first use of ``sqlite3``).
- Nothing to install: ``sqlite3`` is in the standard library.

How to run
----------
::

    python src/lpe/modules/10_storage_caching/src/sqlite_essentials.py

How to test
-----------
::

    python -m pytest tests/modules/test_10_storage_caching.py -k sqlite_essentials

Try it yourself
---------------
1. Remove ``PRAGMA foreign_keys = ON`` from ``connect`` and rerun the demo. Which bad
   insert now succeeds silently?
2. Add ``CHECK (quantity BETWEEN 1 AND 100)`` to ``order_lines`` and write a test that
   inserting 0 raises ``sqlite3.IntegrityError``.
3. Insert 100,000 orders with and without ``idx_orders_customer`` and time
   ``orders_for_customer``. Then time the inserts. What does the index cost?

Further reading
---------------
- sqlite3 module (transactions, adapters): https://docs.python.org/3/library/sqlite3.html
- SQLite foreign keys:         https://www.sqlite.org/foreignkeys.html
- SQLite query planning:       https://www.sqlite.org/queryplanner.html
- EXPLAIN QUERY PLAN:          https://www.sqlite.org/eqp.html
- "Use the index, Luke" (indexing explained): https://use-the-index-luke.com/
- OWASP SQL injection prevention:
  https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html
"""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

# ======================================================================================
# Connections and explicit transactions
# ======================================================================================


def connect(path: str = ":memory:") -> sqlite3.Connection:
    """``:memory:`` is a private, temporary database: perfect for demos and tests."""
    conn = sqlite3.connect(path, isolation_level=None)  # autocommit: WE decide when to BEGIN
    conn.row_factory = sqlite3.Row  # rows support row["column"]
    conn.execute("PRAGMA foreign_keys = ON")  # OFF by default in SQLite, for historical reasons
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    """Everything inside commits together, or (on any exception) not at all."""
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


# ======================================================================================
# Schema: the database enforces the rules too
# ======================================================================================

SCHEMA = """
CREATE TABLE customers (
    id    INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,                         -- no two customers share an email
    name  TEXT NOT NULL CHECK (length(name) > 0)
);
CREATE TABLE products (
    sku         TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0)   -- money as whole cents
);
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),  -- must be a real customer
    created_at  TEXT NOT NULL                                -- ISO-8601, UTC
);
CREATE TABLE order_lines (
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    sku      TEXT NOT NULL REFERENCES products(sku),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, sku)
);
"""


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ======================================================================================
# Money: integer cents in the database, Decimal in the application
# ======================================================================================


def to_cents(amount: Decimal) -> int:
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"{amount} has more than 2 decimal places")
    return int(cents)


def from_cents(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


def float_vs_cents() -> tuple[float, bool, int]:
    """Floats can't represent 0.1 exactly. Integer cents have no such problem.

    (Recent SQLite versions add up floats very carefully in SUM(), which can hide the
    problem in totals, but the stored values themselves are still inexact.)
    """
    conn = connect()
    as_real, equals, as_cents = conn.execute(
        "SELECT 0.1 + 0.2, 0.1 + 0.2 = 0.3, 10 + 20"
    ).fetchone()
    conn.close()
    return as_real, bool(equals), as_cents


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")  # e.g. 2026-11-30T09:15:00+00:00


# ======================================================================================
# Queries
# ======================================================================================


def add_customer(conn: sqlite3.Connection, email: str, name: str) -> int:
    cursor = conn.execute("INSERT INTO customers (email, name) VALUES (?, ?)", (email, name))
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def place_order(conn: sqlite3.Connection, customer_id: int, lines: dict[str, int]) -> int:
    """The order and all its lines are one transaction: no order without its lines."""
    with transaction(conn):
        cursor = conn.execute(
            "INSERT INTO orders (customer_id, created_at) VALUES (?, ?)", (customer_id, now_utc())
        )
        order_id = cursor.lastrowid
        assert order_id is not None
        conn.executemany(
            "INSERT INTO order_lines (order_id, sku, quantity) VALUES (?, ?, ?)",
            [(order_id, sku, quantity) for sku, quantity in lines.items()],
        )
    return order_id


def order_total(conn: sqlite3.Connection, order_id: int) -> Decimal:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(p.price_cents * l.quantity), 0) AS cents
        FROM order_lines l JOIN products p ON p.sku = l.sku
        WHERE l.order_id = ?
        """,
        (order_id,),
    ).fetchone()
    return from_cents(row["cents"])


def find_customer_unsafe(conn: sqlite3.Connection, email: str) -> list[sqlite3.Row]:
    """NEVER do this: the input becomes part of the SQL itself."""
    return conn.execute(
        f"SELECT * FROM customers WHERE email = '{email}'"
    ).fetchall()  # injectable!


def find_customer(conn: sqlite3.Connection, email: str) -> list[sqlite3.Row]:
    """The input is sent separately from the SQL, so it can only ever be a value."""
    return conn.execute("SELECT * FROM customers WHERE email = ?", (email,)).fetchall()


def query_plan(conn: sqlite3.Connection, sql: str, params: tuple[object, ...] = ()) -> str:
    rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
    return " | ".join(row["detail"] for row in rows)


ORDERS_FOR_CUSTOMER = "SELECT id FROM orders WHERE customer_id = ?"


def main() -> None:
    conn = connect()
    create_schema(conn)
    with transaction(conn):
        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?)",
            [
                ("MUG", "Mug", to_cents(Decimal("8.50"))),
                ("TEE", "T-shirt", to_cents(Decimal("19.99"))),
            ],
        )
    ada = add_customer(conn, "ada@example.com", "Ada")
    order_id = place_order(conn, ada, {"MUG": 2, "TEE": 1})
    print(f"order {order_id} total: {order_total(conn, order_id)}")

    print("\n— the database rejects bad data —")
    bad_inserts = [
        (
            "duplicate email",
            "INSERT INTO customers (email, name) VALUES ('ada@example.com', 'Imposter')",
        ),
        ("empty name", "INSERT INTO customers (email, name) VALUES ('x@example.com', '')"),
        ("negative price", "INSERT INTO products VALUES ('BAD', 'Bad', -1)"),
        (
            "unknown customer",
            "INSERT INTO orders (customer_id, created_at) VALUES (999, '2026-11-30')",
        ),
    ]
    for label, sql in bad_inserts:
        try:
            conn.execute(sql)
            print(f"  {label:17} -> accepted?!")
        except sqlite3.IntegrityError as err:
            print(f"  {label:17} -> IntegrityError: {err}")

    print("\n— a failed transaction leaves nothing behind —")
    try:
        place_order(conn, ada, {"MUG": 1, "NOPE": 1})  # second line: unknown product
    except sqlite3.IntegrityError as err:
        print(
            f"  rejected ({err}); orders in table: {conn.execute('SELECT count(*) FROM orders').fetchone()[0]}"
        )

    print("\n— SQL injection —")
    attack = "' OR '1'='1"
    print(
        f"  f-string query with {attack!r}: {len(find_customer_unsafe(conn, attack))} row(s) leaked"
    )
    print(f"  parameterized query:              {len(find_customer(conn, attack))} rows")

    print("\n— money —")
    as_real, equals, as_cents = float_vs_cents()
    print(f"  REAL:  0.1 + 0.2 = {as_real!r}; equal to 0.3? {equals}")
    print(f"  cents: 10 + 20 = {as_cents} -> {from_cents(as_cents)}")

    print("\n— indexes —")
    print("  before:", query_plan(conn, ORDERS_FOR_CUSTOMER, (ada,)))
    conn.execute("CREATE INDEX idx_orders_customer ON orders(customer_id)")
    print("  after: ", query_plan(conn, ORDERS_FOR_CUSTOMER, (ada,)))
    conn.close()


if __name__ == "__main__":
    main()
