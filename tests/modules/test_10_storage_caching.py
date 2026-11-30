"""Tests for module 10_storage_caching.

Highlights:

- **Contract tests** (lesson 2): the same tests run against ``SqliteUnitOfWork`` and
  ``InMemoryUnitOfWork`` through one parametrized fixture. If the fake ever drifts from
  the real implementation, these fail.
- **Fake clocks** for TTLs: no test sleeps to wait for an expiry.
- **Counting the work**: database queries and cache hits are counted, so "the cache
  works" is a checked fact, not a hope.

Run all:        python -m pytest tests/modules/test_10_storage_caching.py
Run one lesson: python -m pytest tests/modules/test_10_storage_caching.py -k cache_aside
"""

from __future__ import annotations

import contextlib
import importlib.util
import random
import sqlite3
import sys
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "10_storage_caching" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"store_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # @dataclass needs this
    spec.loader.exec_module(module)
    return module


essentials = load_lesson("sqlite_essentials")
repos = load_lesson("repository_and_unit_of_work")
migrations = load_lesson("schema_migrations")
caching = load_lesson("caching_basics")
aside = load_lesson("cache_aside_and_invalidation")
practice = load_lesson("storage_in_practice")


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# --- 1. sqlite essentials -------------------------------------------------------------


@pytest.fixture
def shop() -> Iterator[sqlite3.Connection]:
    conn = essentials.connect()
    essentials.create_schema(conn)
    with essentials.transaction(conn):
        conn.execute("INSERT INTO products VALUES ('MUG', 'Mug', 850), ('TEE', 'T-shirt', 1999)")
    yield conn
    conn.close()


def test_sqlite_essentials_order_total_in_exact_money(shop: sqlite3.Connection) -> None:
    customer = essentials.add_customer(shop, "a@x.test", "Ada")
    order_id = essentials.place_order(shop, customer, {"MUG": 2, "TEE": 1})
    assert essentials.order_total(shop, order_id) == Decimal("36.99")
    assert essentials.order_total(shop, 999) == Decimal("0.00")


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "INSERT INTO customers (email, name) VALUES ('a@x.test', 'A'), ('a@x.test', 'B')",
            "UNIQUE",
        ),
        ("INSERT INTO customers (email, name) VALUES ('b@x.test', '')", "CHECK"),
        ("INSERT INTO products VALUES ('BAD', 'Bad', -1)", "CHECK"),
        ("INSERT INTO orders (customer_id, created_at) VALUES (42, 'now')", "FOREIGN KEY"),
        ("INSERT INTO customers (email) VALUES ('c@x.test')", "NOT NULL"),
    ],
)
def test_sqlite_essentials_constraints_reject_bad_data(
    shop: sqlite3.Connection, sql: str, message: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError, match=message):
        shop.execute(sql)


def test_sqlite_essentials_transaction_is_all_or_nothing(shop: sqlite3.Connection) -> None:
    customer = essentials.add_customer(shop, "a@x.test", "Ada")
    with pytest.raises(sqlite3.IntegrityError):
        essentials.place_order(shop, customer, {"MUG": 1, "UNKNOWN": 1})
    assert shop.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
    assert shop.execute("SELECT count(*) FROM order_lines").fetchone()[0] == 0
    assert not shop.in_transaction


def test_sqlite_essentials_parameterized_queries_resist_injection(shop: sqlite3.Connection) -> None:
    essentials.add_customer(shop, "a@x.test", "Ada")
    attack = "' OR '1'='1"
    assert len(essentials.find_customer_unsafe(shop, attack)) == 1  # the vulnerability is real
    assert essentials.find_customer(shop, attack) == []
    assert len(essentials.find_customer(shop, "a@x.test")) == 1


@pytest.mark.parametrize(
    ("amount", "cents"), [("8.50", 850), ("0.01", 1), ("100", 10000), ("0", 0)]
)
def test_sqlite_essentials_cents_round_trip(amount: str, cents: int) -> None:
    assert essentials.to_cents(Decimal(amount)) == cents
    assert essentials.from_cents(cents) == Decimal(amount).quantize(Decimal("0.01"))


def test_sqlite_essentials_cents_refuse_fractions_and_floats_are_inexact() -> None:
    with pytest.raises(ValueError, match="more than 2 decimal places"):
        essentials.to_cents(Decimal("1.005"))
    as_real, equals, as_cents = essentials.float_vs_cents()
    assert (equals, as_cents) == (False, 30)
    assert as_real != 0.3


def test_sqlite_essentials_index_changes_the_query_plan(shop: sqlite3.Connection) -> None:
    sql = essentials.ORDERS_FOR_CUSTOMER
    assert "SCAN" in essentials.query_plan(shop, sql, (1,))
    shop.execute("CREATE INDEX idx_orders_customer ON orders(customer_id)")
    assert "USING" in essentials.query_plan(
        shop, sql, (1,)
    ) and "idx_orders_customer" in essentials.query_plan(shop, sql, (1,))


def test_sqlite_essentials_timestamps_are_iso_utc() -> None:
    stamp = essentials.now_utc()
    assert stamp.endswith("+00:00") and stamp[4] == "-" and "T" in stamp


# --- 2. repository and unit of work (contract tests) ----------------------------------


@pytest.fixture(params=["sqlite", "memory"])
def uow(request: pytest.FixtureRequest) -> Iterator[Any]:
    """Every test using this fixture runs twice: once per implementation."""
    unit = (
        repos.SqliteUnitOfWork.create() if request.param == "sqlite" else repos.InMemoryUnitOfWork()
    )
    repos.open_account(unit, "alice", "Alice", 100_00)
    repos.open_account(unit, "bob", "Bob", 20_00)
    yield unit
    if isinstance(unit, repos.SqliteUnitOfWork):
        unit.close()


def test_repository_and_unit_of_work_transfer_moves_money_and_logs_it(uow: Any) -> None:
    repos.transfer(uow, "alice", "bob", 30_00)
    assert repos.balances(uow, "alice", "bob") == {"alice": 70_00, "bob": 50_00}
    [entry] = uow.ledger.for_account("alice")
    assert (entry.from_account, entry.to_account, entry.amount_cents) == ("alice", "bob", 30_00)


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (("bob", "alice", 999_00), "InsufficientFunds"),
        (("alice", "carol", 1_00), "AccountNotFound"),
        (("alice", "alice", 1_00), "DomainError"),
        (("alice", "bob", 0), "DomainError"),
    ],
)
def test_repository_and_unit_of_work_failed_transfers_change_nothing(
    uow: Any, args: tuple[Any, ...], error: str
) -> None:
    with pytest.raises(repos.DomainError) as excinfo:
        repos.transfer(uow, *args)
    assert type(excinfo.value).__name__ == error
    assert repos.balances(uow, "alice", "bob") == {"alice": 100_00, "bob": 20_00}
    assert uow.ledger.for_account("alice") == []


def test_repository_and_unit_of_work_no_commit_means_rollback(uow: Any) -> None:
    with uow:
        uow.accounts.update(replace(uow.accounts.get("bob"), balance_cents=5))
        uow.ledger.add(repos.LedgerEntry("alice", "bob", 1, "t"))
    assert uow.accounts.get("bob").balance_cents == 20_00
    assert uow.ledger.for_account("bob") == []


def test_repository_and_unit_of_work_exception_rolls_back_earlier_writes(uow: Any) -> None:
    with pytest.raises(RuntimeError), uow:
        uow.accounts.update(replace(uow.accounts.get("alice"), balance_cents=0))
        raise RuntimeError("crash between the two updates")
    assert uow.accounts.get("alice").balance_cents == 100_00


def test_repository_and_unit_of_work_optimistic_locking_prevents_lost_updates(uow: Any) -> None:
    stale = uow.accounts.get("alice")
    repos.transfer(uow, "alice", "bob", 10_00)  # someone else saves first
    with pytest.raises(repos.ConcurrentModification), uow:
        uow.accounts.update(replace(stale, balance_cents=stale.balance_cents + 5_00))
    assert uow.accounts.get("alice").balance_cents == 90_00
    assert uow.accounts.get("alice").version == stale.version + 1


def test_repository_and_unit_of_work_duplicate_and_negative_accounts(uow: Any) -> None:
    with pytest.raises(repos.DomainError):
        repos.open_account(uow, "alice", "Alice again", 0)
    with pytest.raises(repos.DomainError):
        repos.open_account(uow, "carol", "Carol", -1)
    with pytest.raises(repos.AccountNotFound):
        uow.accounts.get("carol")


def test_repository_and_unit_of_work_many_transfers_conserve_money(uow: Any) -> None:
    rng = random.Random(7)
    for _ in range(50):
        source, target = rng.sample(["alice", "bob"], 2)
        with contextlib.suppress(repos.InsufficientFunds):  # some transfers fail: that's fine
            repos.transfer(uow, source, target, rng.randint(1, 5000))
    assert (
        sum(repos.balances(uow, "alice", "bob").values()) == 120_00
    )  # money is never created or lost


# --- 3. schema migrations -------------------------------------------------------------


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = migrations.connect()
    yield conn
    conn.close()


def test_schema_migrations_apply_in_order_and_are_idempotent(db: sqlite3.Connection) -> None:
    assert migrations.migrate(db) == [1, 2, 3, 4]
    assert migrations.current_version(db) == 4
    assert migrations.migrate(db) == []
    assert migrations.columns(db, "customers") == [
        "id",
        "first_name",
        "last_name",
        "email",
        "created_at",
        "display_name",
    ]


def test_schema_migrations_upgrade_keeps_and_backfills_data(db: sqlite3.Connection) -> None:
    migrations.migrate(db, target=2)
    db.execute(
        "INSERT INTO customers (first_name, last_name, email) VALUES ('Ada', 'Lovelace', 'a@x'), ('Lin', '', 'l@x')"
    )
    assert migrations.migrate(db) == [3, 4]
    rows = db.execute(
        "SELECT first_name, display_name, created_at FROM customers ORDER BY id"
    ).fetchall()
    assert rows == [
        ("Ada", "Ada L.", "1970-01-01T00:00:00+00:00"),
        ("Lin", "Lin", "1970-01-01T00:00:00+00:00"),
    ]


def test_schema_migrations_failure_rolls_back_schema_and_version(db: sqlite3.Connection) -> None:
    migrations.migrate(db)
    broken = (
        *migrations.MIGRATIONS,
        migrations.Migration(
            5, "broken", ("ALTER TABLE customers ADD COLUMN tier TEXT", "SELECT * FROM nowhere")
        ),
    )
    with pytest.raises(migrations.MigrationError, match="migration 5"):
        migrations.migrate(db, broken)
    assert migrations.current_version(db) == 4
    assert "tier" not in migrations.columns(db, "customers")
    assert not db.in_transaction


def test_schema_migrations_failing_data_migration_rolls_back(db: sqlite3.Connection) -> None:
    def explode(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE customers SET first_name = 'CHANGED'")
        raise ValueError("bug in backfill")

    migrations.migrate(db)
    db.execute("INSERT INTO customers (first_name, email) VALUES ('Ada', 'a@x')")
    broken = (*migrations.MIGRATIONS, migrations.Migration(5, "bad backfill", (explode,)))
    with pytest.raises(migrations.MigrationError, match="bug in backfill"):
        migrations.migrate(db, broken)
    assert db.execute("SELECT first_name FROM customers").fetchone()[0] == "Ada"


@pytest.mark.parametrize(
    ("history", "message"),
    [
        (lambda m: (m[0], m[2]), "must be 1..2 in order"),
        (lambda m: (m[1], m[0]), "must be 1..2 in order"),
    ],
)
def test_schema_migrations_history_must_be_sequential(
    db: sqlite3.Connection, history: Any, message: str
) -> None:
    with pytest.raises(migrations.MigrationError, match=message):
        migrations.migrate(db, history(migrations.MIGRATIONS))


def test_schema_migrations_refuse_a_newer_database(db: sqlite3.Connection) -> None:
    migrations.migrate(db)
    with pytest.raises(migrations.MigrationError, match="refusing to run"):
        migrations.migrate(db, migrations.MIGRATIONS[:2])


# --- 4. caching basics ----------------------------------------------------------------


def test_caching_basics_lru_cache_memoizes() -> None:
    caching.shipping_zone.cache_clear()
    caching.CALLS.clear()
    for _ in range(3):
        assert caching.shipping_zone("DE", "1") == "north"
    assert caching.shipping_zone("DE", "8") == "south"
    info = caching.shipping_zone.cache_info()
    assert (info.hits, info.misses, caching.CALLS) == (2, 2, ["DE-1", "DE-8"])


def test_caching_basics_cached_mutable_results_are_shared() -> None:
    caching.tags_for.cache_clear()
    caching.tags_for("pan").append("SALE")
    assert caching.tags_for("pan") == ["new", "pan", "SALE"]  # the pitfall, demonstrated
    assert isinstance(caching.safe_tags_for("pan"), tuple)


def test_caching_basics_ttl_expires_exactly_at_ttl() -> None:
    clock = FakeClock()
    cache = caching.TTLCache(ttl=10, clock=clock)
    cache.set("k", "v")
    clock.now = 9.999
    assert cache.get("k") == "v"
    clock.now = 10
    assert cache.get("k") is None
    assert (cache.hits, cache.misses, cache.hit_ratio) == (1, 1, 0.5)


def test_caching_basics_ttl_get_or_load_loads_once_per_period() -> None:
    clock = FakeClock()
    cache = caching.TTLCache(ttl=60, clock=clock)
    loads: list[float] = []

    def load() -> float:
        loads.append(clock.now)
        return 1.0

    for t in (0, 10, 59, 60, 100, 120):
        clock.now = t
        cache.get_or_load("rate", load)
    assert loads == [0, 60, 120]


def test_caching_basics_lru_evicts_least_recently_used() -> None:
    lru = caching.LRUCache(maxsize=2)
    lru.set("a", 1)
    lru.set("b", 2)
    assert lru.get("a") == 1  # touch 'a'
    lru.set("c", 3)  # evicts 'b', not 'a'
    assert (lru.get("b"), lru.get("a"), lru.get("c")) == (None, 1, 3)
    assert lru.evictions == ["b"]
    lru.set("a", 10)  # updating an existing key doesn't grow the cache
    assert lru.keys() == ["c", "a"]
    with pytest.raises(ValueError):
        caching.LRUCache(maxsize=0)


def test_caching_basics_cache_keys_normalise_and_include_everything() -> None:
    key = caching.price_cache_key
    assert key(" mug ", "eur", "GOLD", 1) == key("MUG", "EUR", "gold", 1)
    assert key("MUG", "EUR", "gold", 1) != key("MUG", "EUR", "basic", 1)  # tier matters
    assert key("MUG", "EUR", "gold", 1) != key("MUG", "EUR", "gold", 2)  # version matters


# --- 5. cache-aside and invalidation --------------------------------------------------


@pytest.fixture
def catalog() -> Any:
    clock = FakeClock()
    cat = aside.sample_catalog(aside.FakeRedis(clock=clock))
    cat.clock = clock
    return cat


def test_cache_aside_hits_after_first_load(catalog: Any) -> None:
    for _ in range(5):
        assert catalog.get("MUG").price == Decimal("8.50")
    assert catalog.db.queries == 1
    assert (catalog.stats["miss"], catalog.stats["hit"]) == (1, 4)


def test_cache_aside_serializes_decimals_exactly(catalog: Any) -> None:
    catalog.get("TEE")
    raw = catalog.cache.get(catalog.key("TEE"))
    assert b'"price": "19.99"' in raw  # a string, not a float
    assert aside.Product.from_json(raw).price == Decimal("19.99")


def test_cache_aside_ttl_expiry_reloads(catalog: Any) -> None:
    catalog.jitter = 0
    catalog.get("MUG")
    catalog.clock.now = 299
    catalog.get("MUG")
    catalog.clock.now = 300
    catalog.get("MUG")
    assert catalog.db.queries == 2


def test_cache_aside_invalidation_on_write(catalog: Any) -> None:
    catalog.get("MUG")
    catalog.update_price("MUG", Decimal("9.00"))
    assert catalog.get("MUG").price == Decimal("9.00")


def test_cache_aside_without_invalidation_reads_are_stale(catalog: Any) -> None:
    catalog.get("MUG")
    catalog.update_price("MUG", Decimal("9.00"), invalidate=False)
    assert catalog.get("MUG").price == Decimal("8.50")  # stale
    assert catalog.db.products["MUG"].price == Decimal("9.00")


def test_cache_aside_negative_caching_with_a_shorter_ttl(catalog: Any) -> None:
    catalog.jitter = 0
    for _ in range(5):
        assert catalog.get("NOPE") is None
    assert catalog.db.queries == 1
    catalog.db.save(aside.Product("NOPE", "Now exists", Decimal("1.00")))
    catalog.clock.now = 30  # missing_ttl
    assert catalog.get("NOPE") is not None  # appears after the short TTL


def test_cache_aside_jitter_spreads_ttls(catalog: Any) -> None:
    ttls = set()
    for i in range(10):
        sku = f"S{i}"
        catalog.db.save(aside.Product(sku, sku, Decimal("1.00")))
        catalog.get(sku)
        ttl = catalog.cache.ttl(catalog.key(sku))
        assert 270 <= ttl <= 330
        ttls.add(round(ttl, 3))
    assert len(ttls) > 1


@pytest.mark.parametrize(("protect", "expect_one_query"), [(True, True), (False, False)])
def test_cache_aside_stampede_protection(protect: bool, expect_one_query: bool) -> None:
    cat = aside.sample_catalog(protect_stampede=protect)
    cat.db.latency = 0.02  # slow enough that all threads arrive during the first load
    queries = aside.stampede(cat, "TEE", threads=12)
    assert (queries == 1) is expect_one_query
    if protect:
        assert cat.stats["hit_after_wait"] == 11


def test_cache_aside_namespace_version_invalidates_everything(catalog: Any) -> None:
    catalog.get("MUG")
    catalog.get("TEE")
    catalog.invalidate_all()
    catalog.get("MUG")
    catalog.get("TEE")
    assert catalog.db.queries == 4


# --- 6. storage in practice -----------------------------------------------------------


@pytest.fixture
def service() -> Iterator[Any]:
    conn = practice.open_database()
    svc = practice.CatalogService(conn, practice.TTLStore())
    practice.seed(svc)
    svc.stats.clear()
    yield svc
    conn.close()


def test_storage_in_practice_reads_are_cached(service: Any) -> None:
    for _ in range(5):
        service.get("MUG-1")
    assert service.stats["sql_select"] == 1
    service.in_category("kitchen")
    service.in_category("kitchen")
    assert service.stats["sql_select"] == 2


def test_storage_in_practice_update_is_visible_immediately_everywhere(service: Any) -> None:
    product = service.get("MUG-1")
    service.in_category("kitchen")  # cache the list too
    service.update_price(product, Decimal("9.99"))
    assert service.get("MUG-1").price == Decimal("9.99")
    assert {p.sku: p.price for p in service.in_category("kitchen")}["MUG-1"] == Decimal("9.99")
    assert [p.sku for p in service.in_category("clothing")] == [
        "TEE-1"
    ]  # other categories untouched


def test_storage_in_practice_optimistic_locking(service: Any) -> None:
    a = service.get("MUG-1")
    b = service.get("MUG-1")
    service.update_price(a, Decimal("9.00"))
    with pytest.raises(practice.StaleWrite):
        service.update_price(b, Decimal("1.00"))
    assert service.get("MUG-1").price == Decimal("9.00")


def test_storage_in_practice_invalidation_happens_after_commit(
    service: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the commit fails, the cache must still hold the (still current) old value."""
    product = service.get("MUG-1")
    invalidated: list[str] = []
    monkeypatch.setattr(service, "_invalidate", lambda p: invalidated.append(p.sku))
    with pytest.raises(practice.StaleWrite):
        service.update_price(
            practice.Product("MUG-1", "Mug", "kitchen", Decimal("8.50"), version=99),
            Decimal("1.00"),
        )
    assert invalidated == []  # nothing committed, so nothing invalidated
    service.update_price(product, Decimal("9.00"))
    assert invalidated == ["MUG-1"]


@pytest.mark.parametrize(
    ("product", "message"),
    [
        (("MUG-1", "Dup", "kitchen", "1.00"), "UNIQUE"),
        (("X-1", "", "kitchen", "1.00"), "CHECK"),
        (("X-2", "Odd", "kitchen", "1.999"), "decimal places"),
        (("X-3", "Neg", "kitchen", "-1.00"), "CHECK"),
    ],
)
def test_storage_in_practice_rejects_bad_products(
    service: Any, product: tuple[str, ...], message: str
) -> None:
    sku, name, category, price = product
    with pytest.raises(practice.CatalogError, match=message):
        service.add(practice.Product(sku, name, category, Decimal(price)))
    assert not service._conn.in_transaction


def test_storage_in_practice_unknown_product(service: Any) -> None:
    with pytest.raises(practice.NotFound):
        service.get("NOPE")


def test_storage_in_practice_database_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    conn = practice.open_database(path)
    practice.seed(practice.CatalogService(conn, practice.TTLStore()))
    conn.close()

    reopened = practice.open_database(path)
    assert reopened.execute("PRAGMA user_version").fetchone()[0] == len(practice.MIGRATIONS)
    assert practice.CatalogService(reopened, practice.TTLStore()).get("TEE-1").price == Decimal(
        "19.99"
    )
    reopened.close()


def test_storage_in_practice_ttl_store_incr() -> None:
    store = practice.TTLStore()
    assert [store.incr("n"), store.incr("n"), store.incr("n")] == [1, 2, 3]


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "lesson", [essentials, repos, migrations, caching, aside, practice], ids=lambda m: m.__name__
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
