"""Tests for module 07_api_clients_resilience.

No test touches the network. Two techniques are used:

- **respx** (lessons 1–3) patches httpx itself: you declare routes such as
  ``respx_mock.get("/books/1").respond(200, json=...)``, and any client that uses the
  default transport gets those answers. Routes record their calls, so tests can check
  exactly what was sent (URL, params, headers, body) and how many times.
- **The lessons' own fakes** (lessons 4–6): ``httpx.MockTransport`` handlers, a fake
  clock, and "virtual time" sleeps, so circuit-breaker cool-downs, rate limits, and
  back-offs take no real time.

Run all:        python -m pytest tests/modules/test_07_api_clients_resilience.py
Run one lesson: python -m pytest tests/modules/test_07_api_clients_resilience.py -k circuit_breaker
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import sys
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
import respx
from pydantic import ValidationError

LESSONS_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "lpe"
    / "modules"
    / "07_api_clients_resilience"
    / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"api_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # pydantic and @dataclass need this
    spec.loader.exec_module(module)
    return module


basics = load_lesson("httpx_basics")
typed = load_lesson("typed_api_client")
retries = load_lesson("retries_with_tenacity")
breakers = load_lesson("circuit_breaker_and_fallbacks")
aclient = load_lesson("async_api_client")
practice = load_lesson("resilience_in_practice")

LIBRARY = "https://library.example.test"
SHOP = "https://shop.example.test"


@pytest.fixture
def library_api() -> Iterator[respx.MockRouter]:
    # assert_all_called=False: not every test uses every route it could declare
    with respx.mock(base_url=LIBRARY, assert_all_called=False) as mock:
        yield mock


# --- 1. httpx basics ------------------------------------------------------------------


def test_httpx_basics_list_books_sends_params_and_headers(library_api: respx.MockRouter) -> None:
    route = library_api.get("/books", params={"author": "Jane Austen"}).respond(
        200, json=[{"id": 2, "title": "Emma"}]
    )
    with basics.make_client() as client:
        assert basics.list_books(client, author="Jane Austen") == [{"id": 2, "title": "Emma"}]

    request = route.calls.last.request
    assert request.url.params["author"] == "Jane Austen"
    assert request.headers["Accept"] == "application/json"
    assert request.headers["User-Agent"].startswith("lpe-examples")


def test_httpx_basics_get_book_404_is_none_but_500_raises(library_api: respx.MockRouter) -> None:
    library_api.get("/books/1").respond(200, json={"id": 1})
    library_api.get("/books/2").respond(404)
    library_api.get("/books/3").respond(500)
    with basics.make_client() as client:
        assert basics.get_book(client, 1) == {"id": 1}
        assert basics.get_book(client, 2) is None
        with pytest.raises(httpx.HTTPStatusError) as excinfo:
            basics.get_book(client, 3)
    assert excinfo.value.response.status_code == 500


def test_httpx_basics_create_book_posts_json(library_api: respx.MockRouter) -> None:
    route = library_api.post("/books").respond(
        201, json={"id": 9, "title": "Kindred"}, headers={"Location": "/books/9"}
    )
    with basics.make_client() as client:
        book, location = basics.create_book(client, "Kindred", "Octavia E. Butler")
    assert (book["id"], location) == (9, "/books/9")
    sent = route.calls.last.request
    assert sent.headers["Content-Type"] == "application/json"
    assert json.loads(sent.content) == {"title": "Kindred", "author": "Octavia E. Butler"}


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (httpx.Response(200), "ok"),
        (httpx.Response(503), "HTTP 503 from /x"),
        (httpx.ReadTimeout("slow"), "timed out"),
        (httpx.ConnectTimeout("slow"), "timed out"),
        (httpx.ConnectError("refused"), "network error: ConnectError"),
    ],
)
def test_httpx_basics_describe_failure_covers_the_exception_tree(
    library_api: respx.MockRouter, outcome: Any, expected: str
) -> None:
    library_api.get("/x").mock(side_effect=[outcome])
    with basics.make_client() as client:
        assert basics.describe_failure(client, "/x") == expected


def test_httpx_basics_client_has_timeouts_and_logs() -> None:
    log: list[str] = []
    transport = httpx.MockTransport(basics.make_fake_library_api())
    with basics.make_client(transport, log=log) as client:
        assert client.timeout.connect == 2.0
        assert client.timeout.read == 5.0
        basics.get_book(client, 1)
    assert log == [f"--> GET {LIBRARY}/books/1", "<-- 200 /books/1"]


def test_httpx_basics_fake_api_instances_do_not_share_state() -> None:
    first = httpx.Client(
        base_url=LIBRARY, transport=httpx.MockTransport(basics.make_fake_library_api())
    )
    second = httpx.Client(
        base_url=LIBRARY, transport=httpx.MockTransport(basics.make_fake_library_api())
    )
    with first, second:
        basics.create_book(first, "New", "Someone")
        assert len(basics.list_books(first)) == 4
        assert len(basics.list_books(second)) == 3


# --- 2. typed API client --------------------------------------------------------------


@pytest.fixture
def library() -> Iterator[Any]:
    with typed.LibraryClient(LIBRARY, "s3cret-test-token") as client:  # pragma: allowlist secret
        yield client


def test_typed_api_client_sends_bearer_token_and_parses_model(
    library_api: respx.MockRouter, library: Any
) -> None:
    route = library_api.get("/books/1").respond(
        200, json={"id": 1, "title": "Dune", "author": "Frank Herbert", "isbn": "x"}
    )
    book = library.get_book(1)
    assert book == typed.Book(id=1, title="Dune", author="Frank Herbert")  # isbn ignored
    assert route.calls.last.request.headers["Authorization"] == "Bearer s3cret-test-token"


def test_typed_api_client_token_is_hidden_in_repr() -> None:
    auth = typed.BearerAuth(typed.SecretStr("s3cret-test-token"))  # pragma: allowlist secret
    assert "s3cret" not in repr(auth._token)


@pytest.mark.parametrize(
    ("status", "headers", "error_class"),
    [
        (401, {}, "Unauthorized"),
        (404, {}, "NotFound"),
        (429, {"Retry-After": "7"}, "RateLimited"),
        (503, {}, "ServerError"),
        (418, {}, "ApiError"),
    ],
)
def test_typed_api_client_maps_status_codes_to_domain_errors(
    library_api: respx.MockRouter,
    library: Any,
    status: int,
    headers: dict[str, str],
    error_class: str,
) -> None:
    library_api.get("/books/1").respond(status, headers=headers, json={"detail": "nope"})
    with pytest.raises(typed.ApiError) as excinfo:
        library.get_book(1)
    assert type(excinfo.value).__name__ == error_class  # the exact class, not a parent
    assert excinfo.value.status_code == status
    if status == 429:
        assert excinfo.value.retry_after == 7.0


def test_typed_api_client_wraps_network_and_shape_errors(
    library_api: respx.MockRouter, library: Any
) -> None:
    library_api.get("/books/1").mock(side_effect=httpx.ConnectError("refused"))
    library_api.get("/books/2").respond(200, json={"id": "not-a-number"})
    with pytest.raises(typed.NetworkError) as network:
        library.get_book(1)
    assert isinstance(network.value.__cause__, httpx.ConnectError)  # original kept for debugging
    with pytest.raises(typed.InvalidResponse, match="unexpected response shape"):
        library.get_book(2)


def test_typed_api_client_paginates_lazily(library_api: respx.MockRouter, library: Any) -> None:
    def book(i: int) -> dict[str, Any]:
        return {"id": i, "title": f"T{i}", "author": "A"}

    # respx's ``params=`` matches if these params are PRESENT (others may exist too), and
    # the first matching route wins. So declare the more specific route first.
    second = library_api.get("/books", params={"limit": "2", "cursor": "2"}).respond(
        200, json={"items": [book(3)], "next_cursor": None}
    )
    first = library_api.get("/books", params={"limit": "2"}).respond(
        200, json={"items": [book(1), book(2)], "next_cursor": "2"}
    )
    pages = library.iter_books(page_size=2)
    assert next(pages).id == 1
    assert (first.call_count, second.call_count) == (1, 0)  # page 2 not fetched yet
    assert [b.id for b in pages] == [2, 3]
    assert second.call_count == 1


def test_typed_api_client_detects_a_pagination_loop(
    library_api: respx.MockRouter, library: Any
) -> None:
    library_api.get("/books").respond(200, json={"items": [], "next_cursor": "same"})
    with pytest.raises(typed.InvalidResponse, match="pagination loop"):
        list(library.iter_books())


def test_typed_api_client_validates_input_before_sending(
    library_api: respx.MockRouter, library: Any
) -> None:
    route = library_api.post("/books").respond(201, json={"id": 1, "title": "X", "author": "Y"})
    with pytest.raises(ValidationError):
        typed.NewBook(title="", author="Y")
    assert library.create_book(typed.NewBook(title="X", author="Y")).id == 1
    assert json.loads(route.calls.last.request.content) == {"title": "X", "author": "Y"}


def test_typed_api_client_closes_its_connection_pool() -> None:
    with typed.LibraryClient(LIBRARY, "t") as client:
        assert not client._http.is_closed
    assert client._http.is_closed


# --- 3. retries with tenacity ---------------------------------------------------------


@pytest.fixture
def shop_api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=SHOP, assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Replace tenacity's sleep for both decorated functions: record waits, don't wait."""
    recorded: list[float] = []
    for func in (retries.get_price, retries.create_order):
        monkeypatch.setattr(func.retry, "sleep", recorded.append)
    return recorded


@pytest.mark.parametrize(
    ("exc", "retryable"),
    [
        (httpx.ReadTimeout("t"), True),
        (httpx.ConnectError("c"), True),
        (httpx.RemoteProtocolError("r"), True),
        (ValueError("bug"), False),
    ],
)
def test_retries_with_tenacity_classifies_exceptions(exc: Exception, retryable: bool) -> None:
    assert retries.is_retryable(exc) is retryable


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (503, True), (500, False), (404, False)]
)
def test_retries_with_tenacity_classifies_status_codes(status: int, retryable: bool) -> None:
    request = httpx.Request("GET", SHOP)
    err = httpx.HTTPStatusError(
        "x", request=request, response=httpx.Response(status, request=request)
    )
    assert retries.is_retryable(err) is retryable


def test_retries_with_tenacity_retries_transient_errors(
    shop_api: respx.MockRouter, sleeps: list[float]
) -> None:
    route = shop_api.get("/prices/MUG").mock(
        side_effect=[
            httpx.ReadTimeout("t"),
            httpx.Response(503),
            httpx.Response(200, json={"price": 9.5}),
        ]
    )
    with httpx.Client(base_url=SHOP) as client:
        assert retries.get_price(client, "MUG") == 9.5
    assert route.call_count == 3
    assert len(sleeps) == 2
    assert 0 < sleeps[0] <= 0.2 + 0.2  # initial back-off plus at most the jitter


def test_retries_with_tenacity_honours_retry_after_with_a_cap(
    shop_api: respx.MockRouter, sleeps: list[float]
) -> None:
    shop_api.get("/prices/TEE").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(429, headers={"Retry-After": "9999"}),
            httpx.Response(200, json={"price": 1.0}),
        ]
    )
    with httpx.Client(base_url=SHOP) as client:
        retries.get_price(client, "TEE")
    assert sleeps == [7.0, 30.0]  # the server's hint, but never more than the cap


def test_retries_with_tenacity_does_not_retry_permanent_errors(
    shop_api: respx.MockRouter, sleeps: list[float]
) -> None:
    route = shop_api.get("/prices/NOPE").respond(404)
    with httpx.Client(base_url=SHOP) as client, pytest.raises(httpx.HTTPStatusError):
        retries.get_price(client, "NOPE")
    assert route.call_count == 1
    assert sleeps == []


def test_retries_with_tenacity_gives_up_and_reraises_the_real_error(
    shop_api: respx.MockRouter, sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    route = shop_api.get("/prices/HAT").respond(503)
    with (
        caplog.at_level(logging.WARNING, logger=retries.logger.name),
        httpx.Client(base_url=SHOP) as client,
        pytest.raises(httpx.HTTPStatusError),  # not tenacity.RetryError: reraise=True
    ):
        retries.get_price(client, "HAT")
    assert route.call_count == 4  # stop_after_attempt(4)
    assert len([r for r in caplog.records if "Retrying" in r.getMessage()]) == 3


def test_retries_with_tenacity_idempotency_key_prevents_duplicate_orders(
    sleeps: list[float],
) -> None:
    shop = retries.FlakyShop({"/orders": ["lost-reply"]})
    with httpx.Client(base_url=SHOP, transport=httpx.MockTransport(shop)) as client:
        order = retries.create_order(client, "MUG", 2, idempotency_key="key-123")
    assert shop.calls["/orders"] == 2  # retried after the lost reply...
    assert len(shop.orders) == 1  # ...but only ONE order exists
    assert order["order_id"] == "ord_1"


def test_retries_with_tenacity_without_a_key_a_retry_duplicates_the_order(
    sleeps: list[float],
) -> None:
    shop = retries.FlakyShop({"/orders": ["lost-reply"]})
    with httpx.Client(base_url=SHOP, transport=httpx.MockTransport(shop)) as client:
        retries.create_order(client, "MUG", 2, idempotency_key="")  # no usable key
    assert len(shop.orders) == 2  # the customer was charged twice


def test_retries_with_tenacity_keys_are_unique() -> None:
    assert retries.new_idempotency_key() != retries.new_idempotency_key()


# --- 4. circuit breaker, fallbacks, deadlines -----------------------------------------


@pytest.fixture
def clock() -> Any:
    return breakers.FakeClock()


def failing() -> None:
    raise ConnectionError("down")


def test_circuit_breaker_opens_after_threshold_and_fails_fast(clock: Any) -> None:
    breaker = breakers.CircuitBreaker("svc", failure_threshold=3, reset_timeout=10, clock=clock)
    calls: list[int] = []

    def tracked() -> None:
        calls.append(1)
        failing()

    for _ in range(3):
        with pytest.raises(ConnectionError):
            breaker.call(tracked)
    assert breaker.state == breakers.BreakerState.OPEN
    with pytest.raises(breakers.CircuitOpenError) as excinfo:
        breaker.call(tracked)
    assert len(calls) == 3  # the 4th call never reached the service
    assert excinfo.value.retry_in == pytest.approx(10)


def test_circuit_breaker_half_open_trial_closes_or_reopens(clock: Any) -> None:
    breaker = breakers.CircuitBreaker("svc", failure_threshold=1, reset_timeout=10, clock=clock)
    with pytest.raises(ConnectionError):
        breaker.call(failing)
    clock.advance(10)
    assert breaker.state == breakers.BreakerState.HALF_OPEN
    with pytest.raises(ConnectionError):
        breaker.call(failing)  # trial fails...
    assert breaker.state == breakers.BreakerState.OPEN  # ...so it opens again at once
    clock.advance(10)
    assert breaker.call(lambda: "ok") == "ok"  # trial succeeds
    assert breaker.state == breakers.BreakerState.CLOSED
    assert breaker.transitions == [
        "closed -> open",
        "open -> half_open",
        "half_open -> open",
        "open -> half_open",
        "half_open -> closed",
    ]


def test_circuit_breaker_success_resets_the_failure_streak(clock: Any) -> None:
    breaker = breakers.CircuitBreaker("svc", failure_threshold=2, clock=clock)
    for _ in range(5):  # fail, succeed, fail, succeed...: never 2 in a row
        with pytest.raises(ConnectionError):
            breaker.call(failing)
        breaker.call(lambda: None)
    assert breaker.state == breakers.BreakerState.CLOSED


def test_circuit_breaker_ignores_errors_that_are_not_service_failures(clock: Any) -> None:
    request = httpx.Request("GET", "https://x.test")
    not_found = httpx.HTTPStatusError(
        "404", request=request, response=httpx.Response(404, request=request)
    )
    breaker = breakers.CircuitBreaker(
        "svc", failure_threshold=1, counts_as_failure=breakers.is_service_failure, clock=clock
    )

    def raise_404() -> None:
        raise not_found

    with pytest.raises(httpx.HTTPStatusError):
        breaker.call(raise_404)
    assert breaker.state == breakers.BreakerState.CLOSED


def test_circuit_breaker_stale_cache_and_deadline(clock: Any) -> None:
    cache = breakers.StaleCache(clock=clock)
    assert cache.get("MUG") is None
    cache.put("MUG", 9.99)
    clock.advance(42)
    assert cache.get("MUG") == (9.99, 42)

    deadline = breakers.Deadline(2.0, clock=clock)
    assert deadline.timeout_for_next_call(per_call=0.8) == 0.8
    clock.advance(1.5)
    assert deadline.timeout_for_next_call(per_call=0.8) == pytest.approx(0.5)
    clock.advance(1)
    assert deadline.expired() and deadline.remaining() == 0.0


def test_circuit_breaker_price_service_degrades_gracefully(clock: Any) -> None:
    api = breakers.PricingApi()
    breaker = breakers.CircuitBreaker(
        "pricing",
        failure_threshold=2,
        reset_timeout=30,
        counts_as_failure=breakers.is_service_failure,
        clock=clock,
    )
    transport = httpx.MockTransport(api)
    with httpx.Client(base_url="https://p.test", transport=transport) as client:
        service = breakers.PriceService(
            client, breaker, breakers.StaleCache(clock=clock), default_price=0.0
        )
        assert service.price("NEW").source == "live"

        api.up = False
        assert service.price("NEVER-SEEN") == breakers.PriceAnswer(
            "NEVER-SEEN", 0.0, "default", "HTTPStatusError"
        )
        stale = service.price("NEW")
        assert (stale.source, stale.price) == ("stale", 19.99)

        calls = api.requests
        assert service.price("NEW").note.startswith("circuit open")
        assert api.requests == calls  # fail fast: no request was sent


# --- 5. async API client --------------------------------------------------------------


async def test_async_api_client_token_bucket_paces_requests_in_virtual_time() -> None:
    vt = aclient.VirtualTime()
    bucket = aclient.TokenBucket(rate=5, capacity=2, clock=vt.clock, sleep=vt.sleep)
    for _ in range(10):
        await bucket.acquire()
    assert vt.now == pytest.approx((10 - 2) / 5)  # 2 free (burst), then 1 every 0.2s


async def test_async_api_client_token_bucket_is_safe_under_concurrency() -> None:
    vt = aclient.VirtualTime()
    bucket = aclient.TokenBucket(rate=5, capacity=2, clock=vt.clock, sleep=vt.sleep)
    await asyncio.gather(*(bucket.acquire() for _ in range(10)))
    assert vt.now == pytest.approx(1.6)  # the lock stops two waiters spending one token


def test_async_api_client_token_bucket_validates_arguments() -> None:
    with pytest.raises(ValueError):
        aclient.TokenBucket(rate=0, capacity=1)
    with pytest.raises(ValueError):
        aclient.TokenBucket(rate=1, capacity=0)


async def test_async_api_client_limits_requests_in_flight() -> None:
    in_flight = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.002)
        in_flight -= 1
        return httpx.Response(200, json={"ok": True})

    vt = aclient.VirtualTime()
    policy = aclient.ClientPolicy(rate_per_second=1000, burst=100, max_in_flight=3)
    async with aclient.AsyncCatalogClient(
        "https://c.test",
        policy,
        transport=httpx.MockTransport(handler),
        clock=vt.clock,
        sleep=vt.sleep,
    ) as client:
        results = await client.get_many([f"/i/{n}" for n in range(12)])
    assert all(r == {"ok": True} for r in results.values())
    assert peak == 3


async def test_async_api_client_retries_transient_and_reports_failures() -> None:
    vt = aclient.VirtualTime()
    api = aclient.CatalogApi(flaky_paths={"/items/a": 2, "/items/b": 99})
    async with aclient.AsyncCatalogClient(
        "https://c.test", transport=httpx.MockTransport(api), clock=vt.clock, sleep=vt.sleep
    ) as client:
        results = await client.get_many(["/items/a", "/items/b", "/items/missing"])

    assert results["/items/a"] == {"path": "/items/a", "name": "A"}
    assert results["/items/b"] == "error: HTTP 503"  # gave up after max_attempts
    assert results["/items/missing"] == "error: HTTP 404"
    assert api.calls == {"/items/a": 3, "/items/b": 3, "/items/missing": 1}  # 404: no retry


# --- 6. resilience in practice --------------------------------------------------------


class RatesHarness:
    def __init__(self, **policy: Any) -> None:
        self.vt = practice.VirtualTime()
        self.api = practice.RatesApi()
        self.http = httpx.AsyncClient(
            base_url="https://r.test", transport=httpx.MockTransport(self.api)
        )
        defaults = {"fresh_for": 60, "request_timeout": 0.05, "total_deadline": 0.5}
        self.client = practice.ExchangeRateClient(
            self.http,
            practice.RatesPolicy(**(defaults | policy)),
            clock=self.vt.clock,
            sleep=self.vt.sleep,
        )

    async def eur(self, amount: str = "100") -> Any:
        return await self.client.convert(Decimal(amount), "USD", "EUR")


@pytest.fixture
async def rates() -> Any:
    harness = RatesHarness()
    yield harness
    await harness.http.aclose()


async def test_resilience_in_practice_single_flight_shares_one_request(rates: Any) -> None:
    results = await asyncio.gather(*(rates.eur() for _ in range(50)))
    assert {r.converted for r in results} == {Decimal("92.00")}
    assert rates.api.calls == 1


async def test_resilience_in_practice_fresh_cache_avoids_calls(rates: Any) -> None:
    await rates.eur()
    rates.vt.now += 59
    second = await rates.eur()
    assert (second.source, round(second.age_seconds)) == ("cache", 59)
    assert rates.api.calls == 1


async def test_resilience_in_practice_transient_errors_retried_then_stale(rates: Any) -> None:
    await rates.eur()
    rates.vt.now += 61
    rates.api.mode = "503"
    answer = await rates.eur()
    assert answer.source == "stale" and answer.converted == Decimal("92.00")
    assert rates.api.calls == 1 + 3  # three attempts for the transient 503


async def test_resilience_in_practice_malformed_data_is_not_retried(rates: Any) -> None:
    await rates.eur()
    rates.vt.now += 61
    rates.api.mode = "garbage"
    assert (await rates.eur()).source == "stale"
    assert rates.api.calls == 2  # permanent error: one attempt only


async def test_resilience_in_practice_hanging_api_hits_the_deadline(rates: Any) -> None:
    rates.api.mode = "hang"
    with pytest.raises(practice.RatesUnavailable, match="TimeoutError|TransientApiError"):
        await rates.eur()  # nothing cached yet, so there's nothing to fall back to
    assert rates.client.stats["unavailable"] == 1


async def test_resilience_in_practice_circuit_opens_then_recovers(rates: Any) -> None:
    rates.api.mode = "garbage"
    for _ in range(3):
        with pytest.raises(practice.RatesUnavailable):
            await rates.eur()
    calls = rates.api.calls
    with pytest.raises(practice.RatesUnavailable, match="CircuitOpen"):
        await rates.eur()
    assert rates.api.calls == calls  # failed fast

    rates.api.mode = "ok"
    rates.vt.now += 31  # past reset_timeout
    assert (await rates.eur()).source == "live"


@pytest.mark.parametrize(("amount", "expected"), [("0.125", "0.12"), ("0.135", "0.14")])
async def test_resilience_in_practice_rounds_half_even(
    rates: Any, amount: str, expected: str
) -> None:
    rates.api.rates = {"EUR": "1"}
    assert (await rates.eur(amount)).converted == Decimal(expected)  # banker's rounding


async def test_resilience_in_practice_unknown_target_currency(rates: Any) -> None:
    with pytest.raises(practice.RatesUnavailable, match="USD->XYZ"):
        await rates.client.convert(Decimal("1"), "USD", "XYZ")


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize("lesson", [basics, typed, breakers], ids=lambda m: m.__name__)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()


def test_lesson_demo_runs_retries(sleeps: list[float], capsys: pytest.CaptureFixture[str]) -> None:
    retries.main()  # the `sleeps` fixture removes the real back-off waits
    assert "orders on the server: 1" in capsys.readouterr().out


@pytest.mark.parametrize("lesson", [aclient, practice], ids=lambda m: m.__name__)
async def test_lesson_demo_runs_async(
    lesson: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    await lesson.main()
    assert capsys.readouterr().out.strip()
