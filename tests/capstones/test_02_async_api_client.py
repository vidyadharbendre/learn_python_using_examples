"""Acceptance tests for capstone 02, ``shopclient`` (src/lpe/capstones/02_async_api_client/README.md).

    # the reference solution (default):
    python -m pytest tests/capstones/test_02_async_api_client.py
    # your own: LPE_CAPSTONE_02_DIR is the folder that CONTAINS your shopclient/ package
    LPE_CAPSTONE_02_DIR=~/capstones/02 python -m pytest tests/capstones/test_02_async_api_client.py -k m1

Time is virtual: ``sleep`` advances a ``FixedClock`` instead of waiting, so retries,
rate limits, and breaker cool-downs take no real time.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from pydantic import ValidationError

from lpe.common.errors import AppError
from lpe.common.time import FixedClock

CAPSTONE_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "capstones" / "02_async_api_client"
)
SOLUTION_DIR = Path(os.environ.get("LPE_CAPSTONE_02_DIR", CAPSTONE_DIR)).expanduser().resolve()
sys.path.insert(0, str(CAPSTONE_DIR))  # for fake_shop_server (always this folder's)
sys.path.insert(0, str(SOLUTION_DIR))  # first, so YOUR shopclient wins when the variable is set

try:
    sc: Any = importlib.import_module("shopclient")
except ModuleNotFoundError as err:
    raise ModuleNotFoundError(
        f"no shopclient package found in {SOLUTION_DIR}. Set LPE_CAPSTONE_02_DIR to the folder "
        "that CONTAINS your shopclient/ package (or unset it to test the reference solution)."
    ) from err
fake: Any = importlib.import_module("fake_shop_server")

BASE = "https://shop.example.test"


class VirtualTime:
    def __init__(self) -> None:
        self.clock = FixedClock()
        self.sleeps: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)

    @property
    def elapsed(self) -> float:
        return self.clock.monotonic()


@pytest.fixture
def server() -> Any:
    s = fake.FakeShopServer()
    s.seed(7)
    return s


@pytest.fixture
def vt() -> VirtualTime:
    return VirtualTime()


def make_client(server: Any, vt: VirtualTime, **config: Any) -> Any:
    options = {"base_delay": 0.1, "max_delay": 2.0} | config
    api_key = options.pop("api_key", fake.API_KEY)
    return sc.AsyncShopClient(
        sc.ClientConfig(BASE, api_key, **options),
        transport=httpx.MockTransport(server),
        clock=vt.clock,
        sleep=vt.sleep,
    )


@pytest.fixture
async def client(server: Any, vt: VirtualTime) -> AsyncIterator[Any]:
    async with make_client(server, vt) as c:
        yield c


def product_json(**overrides: Any) -> dict[str, Any]:
    return {"id": "p_1", "name": "Mug", "price": "8.50", "currency": "EUR", "tags": []} | overrides


# --- milestone 1: models and errors -----------------------------------------------------


def test_m1_product_parses_and_ignores_new_fields() -> None:
    product = sc.Product.model_validate(product_json(colour="blue", tags=["kitchen"]))
    assert (product.id, product.price, product.currency, product.tags) == (
        "p_1",
        Decimal("8.50"),
        "EUR",
        ["kitchen"],
    )
    page = sc.Page.model_validate({"items": [product_json()], "next_cursor": None})
    assert page.items[0].name == "Mug" and page.next_cursor is None


@pytest.mark.parametrize(
    "bad",
    [
        {"price": Decimal("-1")},
        {"price": Decimal("1.005")},
        {"currency": "JPY"},
        {"name": ""},
        {"tags": [str(i) for i in range(11)]},
        {"colour": "blue"},  # unknown field: forbidden on requests
    ],
)
def test_m1_product_in_is_strict(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        sc.ProductIn(**({"name": "Mug", "price": Decimal("8.50"), "currency": "EUR"} | bad))


@pytest.mark.parametrize(
    ("name", "retryable"),
    [
        ("Unauthorized", False),
        ("NotFound", False),
        ("InvalidRequest", False),
        ("RateLimited", True),
        ("ServerError", True),
        ("TransportError", True),
        ("InvalidResponse", False),
    ],
)
def test_m1_error_hierarchy_and_retryable_flags(name: str, retryable: bool) -> None:
    cls = getattr(sc, name)
    assert issubclass(cls, sc.ShopError) and issubclass(sc.ShopError, AppError)
    assert cls("x").retryable is retryable


def test_m1_circuit_open_is_a_non_retryable_shop_error() -> None:
    assert issubclass(sc.CircuitOpen, sc.ShopError)
    assert not sc.CircuitOpen.retryable


# --- milestone 2: the client ------------------------------------------------------------


async def test_m2_get_product_sends_auth_agent_and_request_id(client: Any, server: Any) -> None:
    product = await client.get_product("p_1")
    assert (
        isinstance(product, sc.Product)
        and product.name == "Product 1"
        and product.price == Decimal("1.99")
    )
    headers = server.requests[-1].headers
    assert headers["authorization"] == f"Bearer {fake.API_KEY}"
    assert headers["user-agent"] == "shopclient/1.0"
    assert len(headers["x-request-id"]) >= 8


@pytest.mark.parametrize(
    ("setup", "call", "error"),
    [
        (None, ("get_product", "p_999"), "NotFound"),
        ("bad_key", ("get_product", "p_1"), "Unauthorized"),
        ("garbage", ("get_product", "p_1"), "InvalidResponse"),
    ],
)
async def test_m2_http_problems_become_sdk_errors(
    server: Any, vt: VirtualTime, setup: str | None, call: tuple[str, str], error: str
) -> None:
    options: dict[str, Any] = {"api_key": "wrong"} if setup == "bad_key" else {}
    if setup == "garbage":
        server.fail_next("GET /v1/products/p_1", ["garbage"])
    async with make_client(server, vt, **options) as c:
        with pytest.raises(getattr(sc, error)):
            await getattr(c, call[0])(call[1])


async def test_m2_create_product_sends_decimal_strings_and_a_key(client: Any, server: Any) -> None:
    product = await client.create_product(
        sc.ProductIn(name="Mug", price=Decimal("8.50"), currency="EUR", tags=["kitchen"])
    )
    assert product.name == "Mug" and product.id in server.products
    sent = server.requests[-1]
    assert sent.body == {"name": "Mug", "price": "8.50", "currency": "EUR", "tags": ["kitchen"]}
    assert sent.headers.get("idempotency-key")
    await client.create_product(
        sc.ProductIn(name="Pan", price=Decimal("20"), currency="EUR"), idempotency_key="my-key"
    )
    assert server.requests[-1].headers["idempotency-key"] == "my-key"


async def test_m2_invalid_request_lists_the_server_errors(client: Any, server: Any) -> None:
    server.fail_next("POST /v1/products", [422])
    with pytest.raises(sc.InvalidRequest) as excinfo:
        await client.create_product(sc.ProductIn(name="Mug", price=Decimal("1"), currency="EUR"))
    assert excinfo.value.errors  # the details from the response


async def test_m2_list_products_and_close(server: Any, vt: VirtualTime) -> None:
    c = make_client(server, vt)
    page = await c.list_products(limit=3)
    assert [p.id for p in page.items] == ["p_1", "p_2", "p_3"] and page.next_cursor
    nxt = await c.list_products(limit=3, cursor=page.next_cursor)
    assert [p.id for p in nxt.items] == ["p_4", "p_5", "p_6"]
    await c.aclose()
    with pytest.raises(RuntimeError):  # httpx refuses to use a closed client
        await c.get_product("p_1")


# --- milestone 3: pagination and concurrency --------------------------------------------


async def test_m3_iter_products_visits_every_page(client: Any, server: Any) -> None:
    ids = [p.id async for p in client.iter_products(limit=3)]
    assert ids == [f"p_{i}" for i in range(1, 8)]
    assert server.count("GET", "/v1/products") == 3


async def test_m3_iter_products_is_lazy(client: Any, server: Any) -> None:
    stream = client.iter_products(limit=3)
    first = await anext(stream)
    await stream.aclose()
    assert first.id == "p_1" and server.count("GET", "/v1/products") == 1


async def test_m3_get_many_keeps_order_and_returns_errors_in_place(client: Any) -> None:
    results = await client.get_many(["p_3", "p_999", "p_1"])
    assert results[0].id == "p_3" and results[2].id == "p_1"
    assert isinstance(results[1], sc.NotFound)


async def test_m3_get_many_respects_max_concurrency(vt: VirtualTime) -> None:
    server = fake.FakeShopServer(latency=0.003)
    ids = server.seed(20)
    async with make_client(server, vt, max_concurrency=3) as c:
        results = await c.get_many(ids)
    assert [r.id for r in results] == ids
    assert 1 < server.peak_in_flight <= 3


# --- milestone 4: resilience --------------------------------------------------------------


async def test_m4_retries_transient_errors_with_backoff(
    client: Any, server: Any, vt: VirtualTime
) -> None:
    server.fail_next("GET /v1/products/p_1", [503, "timeout"])
    product = await client.get_product("p_1")
    assert product.id == "p_1"
    assert server.count("GET", "/v1/products/p_1") == 3  # 503, timeout, then success
    assert len(vt.sleeps) == 2
    assert (
        0.08 <= vt.sleeps[0] <= 0.12 and 0.16 <= vt.sleeps[1] <= 0.24
    )  # base_delay 0.1, x2, jitter


async def test_m4_gives_up_after_max_attempts(client: Any, server: Any) -> None:
    server.fail_next("GET /v1/products/p_1", [500, 502, 503, 504])
    with pytest.raises(sc.ServerError):
        await client.get_product("p_1")
    assert server.count("GET", "/v1/products/p_1") == 3  # max_attempts


@pytest.mark.parametrize(
    ("status", "error"), [(404, "NotFound"), (422, "InvalidRequest"), (401, "Unauthorized")]
)
async def test_m4_never_retries_permanent_errors(
    client: Any, server: Any, vt: VirtualTime, status: int, error: str
) -> None:
    server.fail_next("GET /v1/products/p_1", [status])
    with pytest.raises(getattr(sc, error)):
        await client.get_product("p_1")
    assert server.count("GET", "/v1/products/p_1") == 1 and vt.sleeps == []


async def test_m4_honours_retry_after_with_a_cap(client: Any, server: Any, vt: VirtualTime) -> None:
    server.fail_next("GET /v1/products/p_1", [429], retry_after=1.5)
    server.fail_next("GET /v1/products/p_2", [429], retry_after=60)
    await client.get_product("p_1")
    await client.get_product("p_2")
    assert vt.sleeps == [1.5, 2.0]  # the server's value, then capped at max_delay


async def test_m4_retries_reuse_request_id_and_idempotency_key(client: Any, server: Any) -> None:
    server.fail_next("POST /v1/products", [503])
    await client.create_product(sc.ProductIn(name="Mug", price=Decimal("8.50"), currency="EUR"))
    posts = [r for r in server.requests if r.method == "POST"]
    assert len(posts) == 2
    assert posts[0].headers["x-request-id"] == posts[1].headers["x-request-id"]
    assert posts[0].headers["idempotency-key"] == posts[1].headers["idempotency-key"]


async def test_m4_retried_create_after_lost_reply_creates_one_product(
    client: Any, server: Any
) -> None:
    before = len(server.products)
    server.fail_next("POST /v1/products", ["timeout"])
    await client.create_product(sc.ProductIn(name="Mug", price=Decimal("8.50"), currency="EUR"))
    assert len(server.products) == before + 1


async def test_m4_rate_limit_spaces_requests(server: Any, vt: VirtualTime) -> None:
    async with make_client(server, vt, rate_limit=10, burst=2) as c:
        for _ in range(7):
            await c.get_product("p_1")
    assert vt.elapsed == pytest.approx((7 - 2) / 10)  # 2 free, then one every 0.1 s


async def test_m4_circuit_breaker_opens_fails_fast_and_recovers(
    server: Any, vt: VirtualTime
) -> None:
    async with make_client(
        server, vt, max_attempts=1, breaker_threshold=3, breaker_reset_after=30
    ) as c:
        server.fail_next("GET /v1/products/p_1", [503, 503, 503])
        for _ in range(3):
            with pytest.raises(sc.ServerError):
                await c.get_product("p_1")
        sent = len(server.requests)
        with pytest.raises(sc.CircuitOpen):
            await c.get_product("p_1")
        assert len(server.requests) == sent  # failed fast: nothing was sent

        await vt.sleep(30)  # cool-down over: one trial request
        server.fail_next("GET /v1/products/p_1", [503])
        with pytest.raises(sc.ServerError):
            await c.get_product("p_1")
        with pytest.raises(sc.CircuitOpen):  # the trial failed: open again
            await c.get_product("p_1")

        await vt.sleep(30)
        assert (await c.get_product("p_1")).id == "p_1"  # the trial succeeded: closed
        assert (await c.get_product("p_2")).id == "p_2"


async def test_m4_not_found_does_not_count_against_the_breaker(
    server: Any, vt: VirtualTime
) -> None:
    async with make_client(server, vt, max_attempts=1, breaker_threshold=2) as c:
        for _ in range(5):
            with pytest.raises(sc.NotFound):
                await c.get_product("p_999")
        assert (await c.get_product("p_1")).id == "p_1"


# --- milestone 5: observability -------------------------------------------------------


async def test_m5_stats_count_what_happened(server: Any, vt: VirtualTime) -> None:
    # 1 request per second: the short retry back-offs don't refill the bucket, so every
    # request after the first must wait for a token.
    async with make_client(
        server, vt, rate_limit=1, burst=1, max_attempts=2, breaker_threshold=2
    ) as c:
        server.fail_next("GET /v1/products/p_1", [503])
        await c.get_product("p_1")  # 2 requests, 1 retry
        await c.get_product("p_2")  # 1 request
        server.fail_next("GET /v1/products/p_3", [503, 503])
        with pytest.raises(sc.ServerError):
            await c.get_product("p_3")  # 2 requests, 1 retry, and the breaker opens
        with pytest.raises(sc.CircuitOpen):
            await c.get_product("p_3")
        stats = c.stats
    assert (stats.requests, stats.retries, stats.breaker_rejections) == (5, 2, 1)
    assert stats.rate_limit_waits == 4  # every request after the first; CircuitOpen sends none


async def test_m5_retries_are_logged(client: Any, server: Any) -> None:
    server.fail_next("GET /v1/products/p_1", [503])
    with structlog.testing.capture_logs() as logs:
        await client.get_product("p_1")
    retries = [e for e in logs if e["event"] == "request_retry"]
    assert len(retries) == 1
    assert retries[0]["attempt"] == 1 and "server" in str(retries[0]["error"])


async def test_m5_end_to_end_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    demo = importlib.import_module("shopclient_demo") if SOLUTION_DIR == CAPSTONE_DIR else None
    if demo is None:
        pytest.skip("the demo belongs to the reference solution")
    await demo.main()
    assert "created after a timeout" in capsys.readouterr().out
