# 07_api_clients_resilience — API Clients That Survive the Real World

The eighth module in the learning path. Your code will call other people's APIs: payment
providers, exchange rates, internal services. Those calls are slow sometimes, fail
sometimes, and occasionally return nonsense. This module teaches you to write HTTP
clients with **httpx** that are typed, testable, and **resilient**: they retry what's
worth retrying, stop calling what's broken, and still give a sensible answer when a
dependency is down.

```
caller ──► cache ──► single-flight ──► circuit breaker ──► deadline ──► retries ──► HTTP call
          (fresh?)   (one fetch for     (fail fast when     (total       (transient   (timeout per
                      many callers)      it keeps failing)   budget)      errors only) attempt)
           └──────────── on failure: stale value (labelled), default, or a clear error ◄──┘
```

## Goals

By the end of this module you should be able to:

- Use `httpx.Client` and `httpx.AsyncClient` with base URLs, headers, timeouts, and pools.
- Wrap an API in a typed client: pydantic response models, domain exceptions, auth, pagination.
- Write retry policies with **tenacity**: what to retry, how many times, how long to wait,
  honouring `Retry-After`, and making POSTs safe with idempotency keys.
- Implement a circuit breaker, fallbacks, and time budgets, and say when each one helps.
- Respect API limits with a token-bucket rate limiter and a concurrency limit.
- Test all of it without a network, using **respx**, `httpx.MockTransport`, and virtual time.

## The resilience toolbox

| Problem | Tool | Lesson |
|---|---|---|
| A request might never finish | a **timeout** on every request (`httpx.Timeout`) | 1 |
| Raw dicts and status codes leak everywhere | a **typed client** + domain exceptions | 2 |
| Brief blips (timeouts, 503, 429) | **retries** with exponential back-off + jitter | 3 |
| A retried POST might happen twice | an **idempotency key** | 3 |
| The service is down for minutes | a **circuit breaker** (fail fast) | 4 |
| You need *some* answer anyway | a **fallback**: stale cache or default, clearly labelled | 4, 6 |
| Retries make one call take too long | a **deadline** (total time budget) | 4, 6 |
| The API allows N requests per second | a **token bucket** rate limiter | 5 |
| 100 callers ask for the same thing at once | **single-flight** (one shared fetch) | 6 |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–06** | pydantic (04), adapters and decorators (05), asyncio, TaskGroup, Semaphore (06) | earlier module READMEs |
| **Python 3.11+** | `asyncio.timeout`, `TaskGroup`, `StrEnum`, `Self` | `python3 --version` |
| **httpx, tenacity, pydantic** | Project dependencies, used by the lessons | `python -c "import httpx, tenacity"` |
| **respx** | Dev dependency, mocks httpx in the tests | `python -c "import respx"` |
| **Basic HTTP** | Methods, status codes (2xx/4xx/5xx), headers | [MDN: HTTP overview](https://developer.mozilla.org/docs/Web/HTTP/Overview) |

No internet connection is needed: every lesson runs against a **fake API**
(`httpx.MockTransport`), so results are the same on every run.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_07_api_clients_resilience.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`httpx_basics.py`](src/httpx_basics.py) | a library API: list, get, create books | `httpx.Client`, params, JSON, `raise_for_status`, `Timeout`, exception tree, event hooks, `MockTransport` |
| 2 | [`typed_api_client.py`](src/typed_api_client.py) | `LibraryClient` with typed methods | pydantic models, domain exceptions, `httpx.Auth`, cursor pagination, transport injection |
| 3 | [`retries_with_tenacity.py`](src/retries_with_tenacity.py) | a flaky shop API: prices and orders | `@retry`, `retry_if_exception`, `stop_*`, `wait_exponential_jitter`, `Retry-After`, idempotency keys |
| 4 | [`circuit_breaker_and_fallbacks.py`](src/circuit_breaker_and_fallbacks.py) | a pricing service that goes down | circuit breaker state machine, `StaleCache`, `Deadline`, injected clock |
| 5 | [`async_api_client.py`](src/async_api_client.py) | fetching a catalogue at 5 requests/second | `httpx.AsyncClient`, `httpx.Limits`, token bucket, `AsyncRetrying`, virtual time |
| 6 | [`resilience_in_practice.py`](src/resilience_in_practice.py) | currency conversion for a checkout | all of the above + TTL cache, stale-if-error, single-flight, `Decimal` rounding |

## How to study each lesson

1. **Read** the header, then run the demo and match each output line to the code path:
   ```bash
   python src/lpe/modules/07_api_clients_resilience/src/circuit_breaker_and_fallbacks.py
   ```
2. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_07_api_clients_resilience.py -k retries_with_tenacity -v
   ```
3. **Read the tests** as documentation: they show how to fake failures with respx
   (`side_effect=[httpx.ReadTimeout(...), httpx.Response(503), ...]`) and how virtual time works.
4. **Break the fake API**: change a fake's script and predict the result before running.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a resilient weather client

Create `src/weather_client_kata.py` and tests in `tests/modules/`:

1. **Model**: `Forecast` (city, `date`, min/max temperature, condition as a `Literal`).
2. **Client**: `WeatherClient.forecast(city) -> Forecast` with an API key header (`SecretStr`),
   mapping 401/404/429/5xx to your own exceptions.
3. **Retries**: retry 429/503/timeouts at most 3 times, honouring `Retry-After`; never retry 404.
4. **Breaker + fallback**: after 3 failures, fail fast for 60 s and serve the last forecast,
   labelled `stale`, if it is less than 6 hours old.
5. **Async batch**: `forecasts(cities)` for 20 cities at ≤ 5 requests/second, ≤ 3 in flight.
6. Test every behaviour with respx or `MockTransport` and a fake clock; no real waiting.
7. Bonus: point it at a real free API (for example [Open-Meteo](https://open-meteo.com/)).

## Notes and common pitfalls

- **Always set a timeout.** httpx defaults to 5 s, but be deliberate: a connect timeout
  (short) and a read timeout (as long as the slowest legitimate answer).
- **Reuse one client per service.** Creating an `httpx.Client` per request throws away the
  connection pool (TCP and TLS handshakes every time). Close it when done (`with`).
- **Retry only transient failures.** A 400 or 404 will fail the same way every time;
  retrying it only adds load. Treat 500 with care: often it's a bug, not a blip.
- **Back off exponentially, with jitter**, and cap the total time. Fixed, instant retries
  from many clients cause "retry storms" that keep a recovering service down.
- **Retries multiply.** 3 retries in your client x 3 in the service you call x 3 in *its*
  dependency = 27 attempts. Retry at one layer, usually the outermost one.
- **Non-idempotent requests need idempotency keys** before you retry them.
- **Label degraded answers.** A stale price shown as live is a bug; a stale price marked
  "as of 10 minutes ago" is a feature. Some data (balances, stock levels) shouldn't be
  served stale at all.
- **Validate responses.** A third-party API can change shape without warning; pydantic
  turns that into one clear error at the boundary.
- **Never log secrets.** Keep tokens in `SecretStr`, and don't log `Authorization` headers.
- **respx `params=` is a "contains" match**, and the first matching route wins: declare
  the most specific routes first (the tests show this).
- **`MockTransport` ignores httpx timeouts** (there's no real network to time out), so
  test hangs with `asyncio.timeout`, as lesson 6 does.

## Further reading

- [httpx documentation](https://www.python-httpx.org/), especially "Advanced" (clients, timeouts, transports)
- [tenacity documentation](https://tenacity.readthedocs.io/)
- [respx documentation](https://lundberg.github.io/respx/)
- [AWS Builders' Library: Timeouts, retries, and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)
- [Martin Fowler: CircuitBreaker](https://martinfowler.com/bliki/CircuitBreaker.html)
- [Stripe: Idempotent requests](https://stripe.com/docs/api/idempotent_requests)
- Michael Nygard: *Release It!* (2nd ed., 2018), the classic book on stability patterns
- [Google SRE book: Addressing Cascading Failures](https://sre.google/sre-book/addressing-cascading-failures/)
- Next: [`08_fastapi_service`](../08_fastapi_service/README.md)
