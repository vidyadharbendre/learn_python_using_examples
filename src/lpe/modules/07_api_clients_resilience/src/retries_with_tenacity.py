"""
Lesson 3 — Retries with tenacity: What, When, How Long, and How Safely
======================================================================

Module 07_api_clients_resilience · Lesson 3 of 6 · Previous: typed_api_client.py · Next: circuit_breaker_and_fallbacks.py

Networks fail briefly all the time: a dropped connection, a server restarting, a burst
of traffic answered with ``503`` or ``429``. Retrying turns many of those blips into
successes. Retrying *badly* (instantly, forever, or on the wrong errors) turns a small
outage into a big one, because every client hammers the struggling server at once.

You wrote ``@retry`` by hand in 05 and 06. In production, use **tenacity**: it is
well-tested, composable, and supports both sync and async code.

What you will learn
-------------------
- The four questions of a retry policy, and tenacity's answer to each:

  ===============================  =======================================================
  Question                         tenacity
  ===============================  =======================================================
  Retry on **what**?               ``retry=retry_if_exception(is_retryable)``
  **How many** times / how long?   ``stop=stop_after_attempt(4) | stop_after_delay(10)``
  How long to **wait** between?    ``wait=wait_exponential_jitter(initial=0.2, max=5)``
  What happens at the **end**?     ``reraise=True``: the caller sees the real error
  ===============================  =======================================================

- **Classifying errors**: retry timeouts, connection errors, 429, 502, 503, 504. Never
  retry 400, 401, 403, 404, or 422: the next attempt gets the same answer.
- **Honouring ``Retry-After``**: a custom wait that uses the server's hint when present.
- **Jitter**: random spread in the waits, so thousands of clients don't retry in lockstep.
- **Idempotency**: GET is safe to retry. A POST that creates an order is not, unless it
  carries an ``Idempotency-Key`` the server uses to detect duplicates.
- ``before_sleep_log``: log every retry (tests check it with ``caplog``).
- Testing without waiting: ``func.retry_with(sleep=...)`` swaps the sleep for a fake.

Key concepts
------------
retry policy · transient vs permanent · exponential back-off · jitter · Retry-After ·
idempotency · idempotency key · retry storms

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 05_design_patterns/decorators_and_proxies.py.
- tenacity and httpx (project dependencies): ``python -c "import tenacity"``.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/retries_with_tenacity.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k retries_with_tenacity

Try it yourself
---------------
1. Change ``is_retryable`` so 500 is retried too. Should it be? (Is a 500 usually a
   temporary problem, or a bug that will fail the same way every time?)
2. Remove the ``Idempotency-Key`` header from ``create_order`` and rerun the demo. How
   many orders does the fake server end up with?
3. Use ``Retrying`` as an iterator (``for attempt in Retrying(...): with attempt: ...``)
   to retry a block of code instead of a whole function.

Further reading
---------------
- tenacity documentation:  https://tenacity.readthedocs.io/
- AWS Builders' Library, "Timeouts, retries, and backoff with jitter":
  https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/
- Stripe, "Designing robust and predictable APIs with idempotency":
  https://stripe.com/blog/idempotency
- MDN, Retry-After header: https://developer.mozilla.org/docs/Web/HTTP/Headers/Retry-After
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from tenacity import (
    RetryCallState,
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    stop_after_delay,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

logger = logging.getLogger(__name__)

BASE_URL = "https://shop.example.test"
RETRYABLE_STATUS = frozenset({429, 502, 503, 504})

# ======================================================================================
# 1. WHAT to retry
# ======================================================================================


def is_retryable(exc: BaseException) -> bool:
    """Transient problems only. A retry must have a real chance of a different answer."""
    if isinstance(exc, httpx.TimeoutException | httpx.ConnectError | httpx.RemoteProtocolError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS
    return False


# ======================================================================================
# 3. HOW LONG to wait: the server's Retry-After hint, else exponential back-off + jitter
# ======================================================================================


class wait_retry_after(wait_base):  # lowercase on purpose, to match tenacity's names
    def __init__(self, fallback: wait_base, cap: float = 30.0) -> None:
        self.fallback = fallback
        self.cap = cap  # never let a server make us wait for an hour

    def __call__(self, retry_state: RetryCallState) -> float:
        exc = retry_state.outcome.exception() if retry_state.outcome else None
        if isinstance(exc, httpx.HTTPStatusError):
            header = exc.response.headers.get("Retry-After")
            if header is not None:
                try:
                    return min(float(header), self.cap)
                except ValueError:
                    pass  # an HTTP-date; fall back to our own back-off
        return float(self.fallback(retry_state))


# One policy, reused by every call to this API.
api_retry = retry(
    retry=retry_if_exception(is_retryable),
    stop=stop_after_attempt(4) | stop_after_delay(10),  # whichever comes first
    wait=wait_retry_after(fallback=wait_exponential_jitter(initial=0.2, max=5, jitter=0.2)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,  # after the last attempt, raise the real error, not tenacity.RetryError
)


@api_retry
def get_price(client: httpx.Client, sku: str) -> float:
    """GET is idempotent: repeating it can't cause harm, so it's always safe to retry."""
    response = client.get(f"/prices/{sku}")
    response.raise_for_status()
    price: float = response.json()["price"]
    return price


@api_retry
def create_order(
    client: httpx.Client, sku: str, quantity: int, idempotency_key: str
) -> dict[str, Any]:
    """POST is NOT idempotent by default. If the server processed the order but the reply
    was lost, a blind retry would order twice. The key lets the server spot the repeat
    and return the original order instead of creating a new one."""
    response = client.post(
        "/orders",
        json={"sku": sku, "quantity": quantity},
        headers={"Idempotency-Key": idempotency_key},
    )
    response.raise_for_status()
    order: dict[str, Any] = response.json()
    return order


def new_idempotency_key() -> str:
    """Create the key ONCE per logical operation, before the first attempt."""
    return str(uuid.uuid4())


# ======================================================================================
# A scripted fake shop API for the demo (the tests use respx)
# ======================================================================================


@dataclass
class FlakyShop:
    """A scripted fake API, passed to ``httpx.MockTransport`` (any callable works).

    ``script[path]`` lists the outcome of each successive call: an HTTP status code,
    ``"timeout"``, ``"lost-reply"`` (the server does the work, then the connection drops),
    or ``"ok"``. After the list runs out, calls succeed.
    """

    script: dict[str, list[int | str]] = field(default_factory=dict)
    calls: dict[str, int] = field(default_factory=dict)
    orders: dict[str, dict[str, Any]] = field(default_factory=dict)  # idempotency key -> order

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        attempt = self.calls.get(path, 0)
        self.calls[path] = attempt + 1
        steps = self.script.get(path, [])
        step = steps[attempt] if attempt < len(steps) else "ok"

        if step == "timeout":
            raise httpx.ReadTimeout("no response", request=request)
        if isinstance(step, int):
            headers = {"Retry-After": "0.05"} if step == 429 else {}
            return httpx.Response(step, headers=headers, json={"detail": f"HTTP {step}"})

        if path.startswith("/prices/"):
            return httpx.Response(200, json={"sku": path.rsplit("/", 1)[1], "price": 9.99})
        if path == "/orders":
            key = request.headers.get("Idempotency-Key") or f"no-key-{attempt}"
            if key not in self.orders:  # first time we see this key: really create it
                order_id = f"ord_{len(self.orders) + 1}"
                self.orders[key] = {"order_id": order_id, **json.loads(request.content)}
            if step == "lost-reply":
                raise httpx.RemoteProtocolError("connection closed before reply", request=request)
            return httpx.Response(201, json=self.orders[key])
        return httpx.Response(404, json={"detail": "not found"})


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="  [retry log] %(message)s")
    shop = FlakyShop(
        {
            "/prices/MUG": ["timeout", 503, "ok"],
            "/prices/TEE": [429],  # Retry-After: 0.05
            "/prices/HAT": [503, 503, 503, 503, 503],  # down for longer than our budget
            "/prices/NOPE": [404],
            "/orders": ["lost-reply"],
        }
    )
    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(shop)) as client:
        for sku in ("MUG", "TEE", "HAT", "NOPE"):
            try:
                print(f"price {sku}: {get_price(client, sku)}")
            except httpx.HTTPStatusError as err:
                print(f"price {sku}: gave up with HTTP {err.response.status_code}")
        print("calls per path:", shop.calls)

        key = new_idempotency_key()
        order = create_order(client, "MUG", 2, idempotency_key=key)
        print("order:", order, "| orders on the server:", len(shop.orders))


if __name__ == "__main__":
    main()
