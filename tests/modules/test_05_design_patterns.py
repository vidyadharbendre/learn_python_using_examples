"""Tests for module 05_design_patterns.

Each pattern is tested through its *behaviour* (what the caller sees), not its internals:
a factory returns something that parses, a cache reduces reads, a chain picks the right
approver. That way you could rewrite a pattern's implementation and keep these tests.

Run all:        python -m pytest tests/modules/test_05_design_patterns.py
Run one lesson: python -m pytest tests/modules/test_05_design_patterns.py -k observer
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "05_design_patterns" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"dp_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # @dataclass needs the module registered
    spec.loader.exec_module(module)
    return module


creational = load_lesson("creational_patterns")
strategy = load_lesson("strategy_and_command")
observer = load_lesson("observer_and_events")
structural = load_lesson("adapter_and_facade")
wrappers = load_lesson("decorators_and_proxies")
practice = load_lesson("patterns_in_practice")


# --- 1. creational: factory, builder, singleton ---------------------------------------


@pytest.mark.parametrize(
    ("filename", "text", "expected_class"),
    [
        ("a.csv", "name\nAda\n", "CsvParser"),
        ("A.CSV", "name\nAda\n", "CsvParser"),  # extensions are case-insensitive
        ("a.json", '[{"name": "Ada"}]', "JsonParser"),
        ("a.properties", "name=Ada", "KeyValueParser"),
    ],
)
def test_creational_factory_picks_parser_by_extension(
    filename: str, text: str, expected_class: str
) -> None:
    parser = creational.parser_for(filename)
    assert type(parser).__name__ == expected_class
    assert parser.parse(text) == [{"name": "Ada"}]


def test_creational_factory_rejects_unknown_extension() -> None:
    with pytest.raises(ValueError, match=r"no parser for '\.xlsx'"):
        creational.parser_for("report.xlsx")


def test_creational_registry_accepts_new_parsers_and_rejects_duplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Work on a copy of the registry so this test can't leak into others.
    monkeypatch.setattr(creational, "_PARSERS", dict(creational._PARSERS))

    @creational.register_parser(".tsv")
    class TsvParser:
        def parse(self, text: str) -> list[dict[str, str]]:
            header, *rows = (line.split("\t") for line in text.splitlines())
            return [dict(zip(header, row, strict=True)) for row in rows]

    assert creational.parser_for("x.tsv").parse("a\tb\n1\t2") == [{"a": "1", "b": "2"}]
    with pytest.raises(ValueError, match="already registered"):
        creational.register_parser(".csv")(TsvParser)


def test_creational_builder_builds_immutable_request() -> None:
    request = (
        creational.RequestBuilder("https://api.example.com/items")
        .method("put")
        .query("page", 2)
        .json_body({"x": 1})
        .timeout(3)
        .build()
    )
    assert request.method == "PUT"
    assert request.full_url() == "https://api.example.com/items?page=2"
    assert request.headers["Content-Type"] == "application/json"
    with pytest.raises(AttributeError):
        request.method = "GET"  # frozen dataclass
    with pytest.raises(TypeError):
        request.headers["X"] = "y"  # read-only mapping


@pytest.mark.parametrize(
    ("builder", "message"),
    [
        (lambda b: b.json_body({"x": 1}), "GET requests cannot have a body"),
        (lambda b: b.timeout(0), "timeout must be positive"),
    ],
)
def test_creational_builder_validates_in_build(builder: Callable[[Any], Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        builder(creational.RequestBuilder("https://x.test")).build()


def test_creational_builder_rejects_bad_url() -> None:
    with pytest.raises(ValueError, match="url must start with"):
        creational.RequestBuilder("ftp://x.test").build()


def test_creational_factory_methods() -> None:
    assert creational.HttpRequest.get("https://x.test").method == "GET"
    post = creational.HttpRequest.post_json("https://x.test", {"a": 1})
    assert (post.method, post.body) == ("POST", '{"a": 1}')


def test_creational_classic_singleton_shares_state() -> None:
    a = creational.LegacyConfigSingleton()
    b = creational.LegacyConfigSingleton()
    assert a is b  # that's the problem the lesson describes: state leaks everywhere


def test_creational_cached_config_reads_env_once(monkeypatch: pytest.MonkeyPatch) -> None:
    creational.get_config.cache_clear()
    monkeypatch.setenv("LPE_ENV", "prod")
    monkeypatch.setenv("LPE_FEATURE_FLAGS", "beta, dark_mode,")
    config = creational.get_config()
    assert config.is_production
    assert config.feature_flags == {"beta", "dark_mode"}

    monkeypatch.setenv("LPE_ENV", "dev")
    assert creational.get_config() is config  # cached: the env change is NOT seen...
    creational.get_config.cache_clear()
    assert creational.get_config().environment == "dev"  # ...until the cache is cleared
    creational.get_config.cache_clear()


# --- 2. strategy and command ----------------------------------------------------------

PARCEL = strategy.Parcel(weight_kg=Decimal("2.0"), distance_km=300)


@pytest.mark.parametrize(
    ("shipping", "expected"),
    [
        (strategy.standard_shipping, Decimal("5.99")),
        (strategy.express_shipping, Decimal("15.39")),
        (strategy.FlatRate(Decimal("3")), Decimal("3.00")),
        (lambda _parcel: Decimal("1.234"), Decimal("1.23")),  # any callable fits
    ],
)
def test_strategy_and_command_checkout_uses_injected_strategy(
    shipping: object, expected: Decimal
) -> None:
    assert strategy.Checkout(shipping).quote(PARCEL) == expected


def test_strategy_and_command_cheapest_picks_lowest() -> None:
    options = {"standard": strategy.standard_shipping, "promo": strategy.FlatRate(Decimal("2"))}
    assert strategy.cheapest(PARCEL, options) == ("promo", Decimal("2.00"))


def test_strategy_and_command_undo_and_redo() -> None:
    editor = strategy.Editor("hello")
    editor.run(strategy.Insert(5, " world"))
    editor.run(strategy.Delete(0, 1))
    editor.run(strategy.Uppercase())
    assert editor.text == "ELLO WORLD"

    assert editor.undo() and editor.text == "ello world"
    assert editor.undo() and editor.text == "hello world"
    assert editor.redo() and editor.text == "ello world"
    assert editor.undo() and editor.undo() and editor.text == "hello"
    assert editor.undo() is False  # nothing left to undo


def test_strategy_and_command_new_command_clears_redo() -> None:
    editor = strategy.Editor("ab")
    editor.run(strategy.Insert(2, "c"))
    editor.undo()
    editor.run(strategy.Insert(0, "_"))
    assert editor.redo() is False
    assert editor.text == "_ab"
    assert len(editor.history()) == 1


# --- 3. observer ------------------------------------------------------------------------


def test_observer_bad_version_works_but_is_coupled() -> None:
    service = observer.OrderServiceBad()
    service.place_order("A-1", "a@x", Decimal("10"))
    assert service.emails_sent == ["a@x"]


def test_observer_publishes_to_all_subscribers() -> None:
    bus = observer.EventBus()
    email, inventory, dashboard = (
        observer.EmailNotifier(),
        observer.Inventory(),
        observer.SalesDashboard(),
    )
    bus.subscribe(observer.OrderPlaced, email.on_order_placed)
    bus.subscribe(observer.OrderPlaced, inventory.on_order_placed)
    bus.subscribe(observer.OrderPlaced, dashboard.on_order_placed)
    bus.subscribe(observer.OrderCancelled, inventory.on_order_cancelled)

    service = observer.OrderService(bus)
    assert service.place_order("A-1", "a@x", Decimal("10")) == []
    service.place_order("A-2", "b@x", Decimal("5.50"))
    service.cancel_order("A-1", "changed mind")

    assert len(email.sent) == 2
    assert inventory.reserved == {"A-2"}
    assert dashboard.revenue == Decimal("15.50")


def test_observer_base_class_subscribers_hear_subclass_events() -> None:
    bus = observer.EventBus()
    audit = observer.AuditLog()
    bus.subscribe(observer.OrderEvent, audit.on_any_order_event)
    bus.publish(observer.OrderPlaced("A-1", "a@x", Decimal("1")))
    bus.publish(observer.OrderCancelled("A-1", "x"))
    assert audit.lines == ["OrderPlaced(A-1)", "OrderCancelled(A-1)"]


def test_observer_unsubscribe_stops_delivery() -> None:
    bus = observer.EventBus()
    received: list[object] = []
    unsubscribe = bus.subscribe(observer.OrderPlaced, received.append)
    bus.publish(observer.OrderPlaced("A-1", "a@x", Decimal("1")))
    unsubscribe()
    unsubscribe()  # safe to call twice
    bus.publish(observer.OrderPlaced("A-2", "a@x", Decimal("1")))
    assert len(received) == 1
    assert bus.subscriber_count(observer.OrderPlaced) == 0


def test_observer_failing_subscriber_does_not_stop_others() -> None:
    bus = observer.EventBus()
    received: list[object] = []

    def broken(event: object) -> None:
        raise RuntimeError("boom")

    bus.subscribe(observer.OrderPlaced, broken)
    bus.subscribe(observer.OrderPlaced, received.append)
    errors = bus.publish(observer.OrderPlaced("A-1", "a@x", Decimal("1")))

    assert len(received) == 1
    assert [type(e.error) for e in errors] == [RuntimeError]
    assert errors[0].handler.endswith("broken")


# --- 4. adapter and facade ------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "ok", "error_part"),
    [
        ("tok_visa", True, ""),
        ("tok_declined", False, "insufficient_funds"),
        ("tok_network_down", False, "gateway error E_NET"),
    ],
)
def test_adapter_and_facade_adapter_translates_vendor_responses(
    token: str, ok: bool, error_part: str
) -> None:
    result = structural.AcmePayAdapter(structural.AcmePayClient()).charge(
        Decimal("12.50"), "USD", token
    )
    assert result.ok is ok
    assert error_part in result.error
    assert result.reference.startswith("acme_") is ok


def test_adapter_and_facade_adapter_converts_units() -> None:
    client = structural.AcmePayClient()
    structural.AcmePayAdapter(client).charge(Decimal("12.50"), "EUR", "tok_visa")
    assert client.calls == [{"cents": 1250, "curr_code": "EU", "card": "tok_visa"}]


def test_adapter_and_facade_adapter_rejects_unsupported_currency_without_calling_vendor() -> None:
    client = structural.AcmePayClient()
    result = structural.AcmePayAdapter(client).charge(Decimal("1"), "JPY", "tok_visa")
    assert not result.ok and "JPY" in result.error
    assert client.calls == []


def make_checkout(gateway: object, stock: dict[str, int]) -> tuple[Any, Any, Any, Any]:
    inventory = structural.InventoryService(stock=stock)
    shipping = structural.ShippingService()
    notifications = structural.NotificationService()
    facade = structural.CheckoutFacade(inventory, gateway, shipping, notifications)
    return facade, inventory, shipping, notifications


CART = [
    structural.CartLine("MUG", 2, Decimal("8.00")),
    structural.CartLine("TEE", 1, Decimal("20.00")),
]


def test_adapter_and_facade_successful_order() -> None:
    gateway = structural.FakeGateway()
    facade, inventory, shipping, notifications = make_checkout(gateway, {"MUG": 5, "TEE": 1})
    receipt = facade.place_order("O-1", CART, "tok", "a@x", "1 Main St")

    assert receipt.ok and receipt.total == Decimal("36.00")
    assert gateway.charges == [(Decimal("36.00"), "USD")]
    assert inventory.stock == {"MUG": 3, "TEE": 0}
    assert shipping.labels == ["LBL-O-1 -> 1 Main St"]
    assert len(notifications.outbox) == 1


@pytest.mark.parametrize(
    ("approve", "stock", "error_part"),
    [
        (False, {"MUG": 5, "TEE": 1}, "payment: declined"),
        (True, {"MUG": 5, "TEE": 0}, "only 0 x TEE left"),  # 2nd line fails after the 1st
    ],
)
def test_adapter_and_facade_failure_rolls_back_stock(
    approve: bool, stock: dict[str, int], error_part: str
) -> None:
    before = dict(stock)
    facade, inventory, shipping, notifications = make_checkout(
        structural.FakeGateway(approve=approve), stock
    )
    receipt = facade.place_order("O-1", CART, "tok", "a@x", "addr")

    assert not receipt.ok and error_part in receipt.error
    assert inventory.stock == before
    assert shipping.labels == [] and notifications.outbox == []


# --- 5. decorators and proxies --------------------------------------------------------

# Lessons are loaded by path, so mypy sees them as untyped. Give the two decorator
# factories a type here so mypy (strict, via pre-commit) accepts the @ syntax below.
Decorator = Callable[[Callable[..., Any]], Callable[..., Any]]
logged: Callable[..., Decorator] = wrappers.logged
retry: Callable[..., Decorator] = wrappers.retry


def test_decorators_and_proxies_logged_keeps_metadata_and_logs() -> None:
    log: list[str] = []

    @logged(log.append)
    def greet(name: str, punctuation: str = "!") -> str:
        """Say hello."""
        return f"hi {name}{punctuation}"

    assert greet("Ada", punctuation="?") == "hi Ada?"
    assert log == ["greet('Ada', punctuation='?') -> 'hi Ada?'"]
    assert (greet.__name__, greet.__doc__) == ("greet", "Say hello.")


def test_decorators_and_proxies_retry_succeeds_with_backoff() -> None:
    sleeps: list[float] = []
    calls: list[int] = []

    @retry(times=4, exceptions=(ConnectionError,), base_delay=0.5, sleep=sleeps.append)
    def flaky() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError
        return "ok"

    assert flaky() == "ok"
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]  # exponential back-off, and no real waiting in tests


def test_decorators_and_proxies_retry_gives_up_and_reraises() -> None:
    sleeps: list[float] = []

    @retry(times=3, exceptions=(ConnectionError,), sleep=sleeps.append)
    def always_down() -> None:
        raise ConnectionError("still down")

    with pytest.raises(ConnectionError, match="still down"):
        always_down()
    assert len(sleeps) == 2  # 3 attempts, 2 waits between them


def test_decorators_and_proxies_retry_ignores_other_exceptions() -> None:
    calls: list[int] = []

    @retry(times=3, exceptions=(ConnectionError,), sleep=lambda _s: None)
    def bug() -> None:
        calls.append(1)
        raise KeyError("a bug, not a network blip")

    with pytest.raises(KeyError):
        bug()
    assert len(calls) == 1  # never retry programming errors


def test_decorators_and_proxies_retry_validates_times() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        retry(times=0)


def test_decorators_and_proxies_cache_reduces_reads_and_stays_fresh() -> None:
    slow = wrappers.SlowRepository({"a": "1"})
    repo = wrappers.CachingRepository(slow)
    assert [repo.get("a"), repo.get("a"), repo.get("missing"), repo.get("missing")] == [
        "1",
        "1",
        None,
        None,
    ]
    assert slow.reads == 2  # misses are cached too

    repo.put("a", "2")
    assert repo.get("a") == "2"  # put updated the cache: no stale read
    repo.clear()
    assert repo.get("a") == "2" and slow.reads == 3


def test_decorators_and_proxies_decorators_stack() -> None:
    slow = wrappers.SlowRepository({"a": "1"})
    counting = wrappers.CountingRepository(slow)
    repo = wrappers.CachingRepository(counting)
    for _ in range(5):
        repo.get("a")
    repo.put("b", "2")
    assert (counting.gets, counting.puts, slow.reads) == (1, 1, 1)


def test_decorators_and_proxies_read_only_proxy() -> None:
    proxy = wrappers.ReadOnlyProxy(wrappers.SlowRepository({"a": "1"}))
    assert proxy.get("a") == "1"
    with pytest.raises(PermissionError, match="read-only"):
        proxy.put("a", "2")


def test_decorators_and_proxies_lazy_proxy_creates_on_first_use() -> None:
    created: list[int] = []

    def factory() -> Any:
        created.append(1)
        return wrappers.SlowRepository({"a": "1"})

    lazy = wrappers.LazyRepository(factory)
    assert not lazy.is_loaded and created == []
    lazy.put("b", "2")
    assert lazy.get("a") == "1" and lazy.get("b") == "2"
    assert created == [1]  # created exactly once


# --- 6. patterns in practice ----------------------------------------------------------


def expense(amount: str, *, receipt: bool = True) -> Any:
    return practice.Expense("E-1", "ada", Decimal(amount), "misc", has_receipt=receipt)


@pytest.mark.parametrize(
    ("amount", "receipt", "approved", "by"),
    [
        ("10", True, True, "auto"),
        ("20", False, True, "auto"),  # under the receipt limit: no receipt needed
        ("50", True, True, "manager"),
        ("1000", True, True, "manager"),  # limits are inclusive
        ("1000.01", True, True, "director"),
        ("10000", True, True, "director"),
        ("10000.01", True, False, "policy"),
        ("30", False, False, "policy"),
    ],
)
def test_patterns_in_practice_chain_routes_to_right_approver(
    amount: str, receipt: bool, approved: bool, by: str
) -> None:
    decision = practice.build_chain().decide(expense(amount, receipt=receipt))
    assert (decision.approved, decision.by) == (approved, by)


def test_patterns_in_practice_optional_rule_can_be_left_out() -> None:
    policy = {k: v for k, v in practice.DEFAULT_POLICY.items() if k != "auto_approve_under"}
    assert practice.build_chain(policy).decide(expense("10")).by == "manager"


def test_patterns_in_practice_empty_chain_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one approver"):
        practice.ApprovalChain([])


def test_patterns_in_practice_state_machine_blocks_invalid_transitions() -> None:
    item = expense("10")
    with pytest.raises(practice.InvalidTransition, match="draft -> paid"):
        item.move_to(practice.Status.PAID)
    item.move_to(practice.Status.SUBMITTED)
    item.move_to(practice.Status.APPROVED)
    item.move_to(practice.Status.PAID)
    for status in practice.Status:
        with pytest.raises(practice.InvalidTransition):
            item.move_to(status)  # PAID is final


def test_patterns_in_practice_every_status_has_a_transition_entry() -> None:
    assert set(practice.ALLOWED_TRANSITIONS) == set(practice.Status)


def test_patterns_in_practice_workflow_notifies_listeners() -> None:
    events: list[Any] = []
    workflow = practice.ExpenseWorkflow(practice.build_chain(), [events.append])
    item = expense("80", receipt=False)

    decision = workflow.submit(item)
    assert not decision.approved and item.status == practice.Status.REJECTED
    with pytest.raises(practice.InvalidTransition):
        workflow.pay(item)

    item.has_receipt = True
    workflow.reopen(item)
    assert workflow.submit(item).approved
    workflow.pay(item)

    statuses = [(e.old, e.new) for e in events]
    S = practice.Status
    assert statuses == [
        (S.DRAFT, S.SUBMITTED),
        (S.SUBMITTED, S.REJECTED),
        (S.REJECTED, S.DRAFT),
        (S.DRAFT, S.SUBMITTED),
        (S.SUBMITTED, S.APPROVED),
        (S.APPROVED, S.PAID),
    ]
    assert item.history[-1] == "approved -> paid"


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "lesson",
    [creational, strategy, observer, structural, wrappers, practice],
    ids=lambda m: m.__name__,
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    if lesson is creational:
        creational.get_config.cache_clear()
    lesson.main()
    assert capsys.readouterr().out.strip()
