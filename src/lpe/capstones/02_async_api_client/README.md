# Capstone 02 — `shopclient`: an Async SDK for a Flaky, Rate-Limited API

**Build the Python SDK a company would publish for its API.** Callers should get typed
objects and clear exceptions, never raw JSON or `httpx` errors. Underneath, the SDK must
survive what real APIs do: pages of results, rate limits, slow responses, and outages.

```python
async with AsyncShopClient(ClientConfig("https://api.shop.example", api_key)) as shop:
    product = await shop.get_product("p_42")  # -> Product (typed)
    async for p in shop.iter_products(limit=100):  # every page, lazily
        ...
    results = await shop.get_many(["p_1", "p_2", "p_999"])  # concurrent, in order
    new = await shop.create_product(ProductIn(name="Mug", price=Decimal("8.50"), currency="EUR"))
```

## How capstones work

Read [the capstones overview](../README.md) first. In short: this README is the spec,
`tests/capstones/test_02_async_api_client.py` holds the acceptance tests (grouped
`test_m1_...` to `test_m5_...`), and `shopclient/` is a reference solution to compare with
*after* building yours. To run the tests against your own package:

```bash
LPE_CAPSTONE_02_DIR=~/capstones/02 python -m pytest tests/capstones/test_02_async_api_client.py -k m1 -v
```

`LPE_CAPSTONE_02_DIR` is the folder that *contains* your `shopclient/` package. The tests
always use this folder's `fake_shop_server.py`, so you build against the same API.

## The Shop API (the server you're building a client for)

[`fake_shop_server.py`](fake_shop_server.py) implements it in-process as an
`httpx.MockTransport` handler: `httpx.AsyncClient(transport=httpx.MockTransport(server))`.

| Request | Success | Errors |
|---|---|---|
| `GET /v1/products/{id}` | `200` product | `404` |
| `GET /v1/products?limit=&cursor=` | `200` `{"items": [...], "next_cursor": "..." \| null}` (`limit` 1–100) | `422` |
| `POST /v1/products` with optional `Idempotency-Key` header | `201` product (`200` + `Idempotent-Replayed: true` for a repeated key) | `422` `{"detail": [{"field", "msg"}]}` |
| any | | `401` without `Authorization: Bearer <key>`; `429` (maybe with `Retry-After` seconds); `5xx` |

A product is `{"id": "p_1", "name": "...", "price": "12.50", "currency": "EUR"|"USD"|"GBP", "tags": [...]}`.
Prices are **decimal strings**. The server may add fields in future versions.

Tests script failures with `server.fail_next("GET /v1/products/p_1", [503, 429, "timeout", "garbage"], retry_after=2)`.

## Skills used

| From module | You'll use |
|---|---|
| 04 pydantic | response models (`extra="ignore"`) and request models (`extra="forbid"`), `Decimal` |
| 06 asyncio | `AsyncClient`, `TaskGroup`, `Semaphore`, async generators, `asyncio.Lock` |
| 07 API clients | error mapping, retries, `Retry-After`, idempotency keys, token bucket, circuit breaker |
| 03 testing | virtual time: a `FixedClock` plus an async `sleep` that advances it |
| `lpe.common` | `errors.AppError` (retryable flags), `retry.RetryPolicy`, `time.Clock`/`FixedClock`, `logging` |

## Requirements

### Milestone 1 — models and errors (`-k m1`)

- `Product` (`id`, `name`, `price: Decimal`, `currency`, `tags`) ignores unknown fields.
  `Page` has `items: list[Product]` and `next_cursor: str | None`.
- `ProductIn` (`name` 1–200 chars, `price > 0` with at most 2 decimal places, `currency` one
  of `EUR`/`USD`/`GBP`, `tags` at most 10) **forbids** unknown fields. Invalid input raises
  pydantic's `ValidationError` before any request is sent.
- Errors, all subclasses of `ShopError`, which subclasses `lpe.common.errors.AppError`:
  `Unauthorized` (401), `NotFound` (404), `InvalidRequest` (422, with an `.errors` list),
  `RateLimited` (429, with `.retry_after: float | None`), `ServerError` (5xx),
  `TransportError` (timeouts and connection problems), `InvalidResponse` (a body that
  doesn't match the models), `CircuitOpen`.
- `.retryable` is `True` exactly for `RateLimited`, `ServerError`, and `TransportError`.

### Milestone 2 — the client (`-k m2`)

- `ClientConfig(base_url, api_key, timeout=5.0, max_attempts=3, base_delay=0.2,
  max_delay=5.0, rate_limit=None, burst=5, breaker_threshold=5, breaker_reset_after=30.0,
  max_concurrency=10, user_agent="shopclient/1.0")`.
- `AsyncShopClient(config, *, transport=None, clock=None, sleep=asyncio.sleep, rng=None)`,
  usable as `async with` (closing its connection pool) or with `await client.aclose()`.
- Every request sends `Authorization: Bearer <api_key>`, `User-Agent`, and an
  `X-Request-ID`.
- `get_product(id) -> Product`; `create_product(data: ProductIn, *, idempotency_key=None) -> Product`
  sends the price as a **string** and always sends an `Idempotency-Key` (a new random one
  when not given); `list_products(*, limit=50, cursor=None) -> Page`.
- HTTP errors become the exceptions above. A 2xx body that doesn't parse raises `InvalidResponse`.

### Milestone 3 — pagination and concurrency (`-k m3`)

- `iter_products(*, limit=50)` is an **async generator** over every product, requesting the
  next page only when the current one is used up.
- `get_many(ids) -> list[Product | ShopError]` fetches concurrently, never more than
  `max_concurrency` requests in flight. Results are **in the same order as `ids`**; a
  failure is returned in its slot, not raised.

### Milestone 4 — resilience (`-k m4`)

- Retryable errors are retried up to `max_attempts` attempts in total, with exponential
  back-off from `base_delay`, waiting with the injected `sleep`. Non-retryable errors are
  never retried. After the last attempt, the last error is raised.
- A `429` with `Retry-After` waits that many seconds (capped at `max_delay`) instead of the
  normal back-off.
- All attempts of one call share the **same** `X-Request-ID` and, for `create_product`,
  the same `Idempotency-Key`, so a retried create never creates two products.
- With `rate_limit` set, requests are spaced to at most `rate_limit` per second on average,
  with bursts of up to `burst` (a token bucket on the injected clock).
- A **circuit breaker** opens after `breaker_threshold` consecutive failed *attempts*
  (5xx, 429, or transport errors; a 404 or 422 is not a failure of the service). While open,
  calls raise `CircuitOpen` **without sending a request**. After `breaker_reset_after`
  seconds one trial request is allowed: success closes the breaker, failure re-opens it.

### Milestone 5 — observability (`-k m5`)

- `client.stats` (`ClientStats`) counts `requests` (actually sent), `retries`,
  `rate_limit_waits`, and `breaker_rejections`.
- Every retry is logged with structlog as an event named `request_retry`, including the
  attempt number and the error code.

## Public API

```python
from shopclient import AsyncShopClient, ClientConfig, ClientStats
from shopclient import Page, Product, ProductIn
from shopclient import CircuitOpen, InvalidRequest, InvalidResponse, NotFound, RateLimited
from shopclient import ServerError, ShopError, TransportError, Unauthorized
```

## Try the reference solution

```bash
python src/lpe/capstones/02_async_api_client/shopclient_demo.py
python -m pytest tests/capstones/test_02_async_api_client.py -v
```

## Stretch goals (not tested)

1. A **sync facade**, `ShopClient`, that wraps the async one for scripts and notebooks.
   What's the catch with calling `asyncio.run` per method?
2. **Response caching** with ETags: send `If-None-Match`, handle `304 Not Modified`
   (extend the fake server too).
3. **OpenTelemetry**: a span per request with the request ID as an attribute (module 11).
4. Generate the models from an OpenAPI document instead of writing them by hand.

## Design notes (read after building yours)

- **One request path.** Breaker, rate limiter, timeout, error mapping, and retries live in
  `_request`/`_send_once`, so every endpoint gets all of them, and none can forget one.
- **Order matters**: the breaker is checked first (an open circuit shouldn't use up
  rate-limit tokens), and the rate limiter applies to every *attempt*, retries included.
- **A 404 is a healthy answer.** The breaker counts only failures that mean "the service
  is in trouble", so a burst of lookups for missing products can't open it.
- **The retry loop is written out** rather than calling `lpe.common.retry.aretry_call`,
  because the server's `Retry-After` must override the computed delay. It still uses the
  shared `RetryPolicy` for delays and the retryable decision.
- **Virtual time** makes the slow parts instant: the tests' `sleep` advances a
  `FixedClock`, so a 30-second breaker cool-down takes microseconds.
