"""A fake "Shop API" for capstone 02: the server your SDK talks to.

It is an async ``httpx.MockTransport`` handler, so it runs in-process with no network.
Plug it into any ``httpx.AsyncClient`` with ``transport=httpx.MockTransport(server)``.
The README's "The Shop API" section describes the contract it implements.

Tests (and you, while developing) can script failures::

    server = FakeShopServer()
    server.fail_next("GET /v1/products/p_1", [503, 503])     # two failures, then normal
    server.fail_next("GET /v1/products", [429], retry_after=2)
    server.fail_next("POST /v1/products", ["timeout"])        # raises httpx.ReadTimeout
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

API_KEY = "test-key"  # pragma: allowlist secret  (a placeholder for the fake server)
CURRENCIES = {"EUR", "USD", "GBP"}


@dataclass
class RecordedRequest:
    method: str
    path: str
    params: dict[str, str]
    headers: dict[str, str]
    body: Any


@dataclass
class FakeShopServer:
    api_key: str = API_KEY
    latency: float = 0.0  # real seconds of asyncio.sleep per request (to test concurrency)
    products: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[RecordedRequest] = field(default_factory=list)
    in_flight: int = 0
    peak_in_flight: int = 0
    _failures: dict[str, list[int | str]] = field(default_factory=dict)
    _retry_after: dict[str, float] = field(default_factory=dict)
    _idempotency: dict[str, str] = field(default_factory=dict)  # key -> product id
    _next_id: int = 1

    # --- set-up helpers for tests and demos -----------------------------------------------

    def seed(self, count: int, *, currency: str = "EUR") -> list[str]:
        ids = []
        for _ in range(count):
            n = self._next_id
            ids.append(
                self._store(
                    {"name": f"Product {n}", "price": f"{n}.99", "currency": currency, "tags": []}
                )
            )
        return ids

    def fail_next(
        self, route: str, outcomes: list[int | str], *, retry_after: float | None = None
    ) -> None:
        """``route`` is ``"METHOD /path"`` (a prefix match on the path). Each outcome is an
        HTTP status, ``"timeout"``, or ``"garbage"`` (200 with an invalid body)."""
        self._failures.setdefault(route, []).extend(outcomes)
        if retry_after is not None:
            self._retry_after[route] = retry_after

    def count(self, method: str, path: str) -> int:
        return sum(1 for r in self.requests if r.method == method and r.path == path)

    def _store(self, data: dict[str, Any]) -> str:
        product_id = f"p_{self._next_id}"
        self._next_id += 1
        self.products[product_id] = {"id": product_id, **data}
        return product_id

    # --- the HTTP handler ---------------------------------------------------------------

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            if self.latency:
                await asyncio.sleep(self.latency)
            return self._handle(request)
        finally:
            self.in_flight -= 1

    def _scripted(self, request: httpx.Request) -> httpx.Response | None:
        for route, outcomes in self._failures.items():
            method, _, prefix = route.partition(" ")
            if request.method == method and request.url.path.startswith(prefix) and outcomes:
                outcome = outcomes.pop(0)
                if outcome == "timeout":
                    raise httpx.ReadTimeout("fake server: no response", request=request)
                if outcome == "garbage":
                    return httpx.Response(200, content=b"<html>not json</html>")
                headers = (
                    {"Retry-After": f"{self._retry_after[route]:g}"}
                    if route in self._retry_after and outcome == 429
                    else {}
                )
                return httpx.Response(
                    int(outcome), json={"detail": f"scripted {outcome}"}, headers=headers
                )
        return None

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            RecordedRequest(
                request.method,
                request.url.path,
                dict(request.url.params),
                dict(request.headers),
                body,
            )
        )
        if request.headers.get("authorization") != f"Bearer {self.api_key}":
            return httpx.Response(401, json={"detail": "missing or invalid API key"})
        scripted = self._scripted(request)
        if scripted is not None:
            return scripted

        path, method = request.url.path, request.method
        if path == "/v1/products" and method == "GET":
            return self._list(request)
        if path == "/v1/products" and method == "POST":
            return self._create(request, body)
        if path.startswith("/v1/products/") and method == "GET":
            product = self.products.get(path.rsplit("/", 1)[1])
            return (
                httpx.Response(200, json=product)
                if product
                else httpx.Response(404, json={"detail": "product not found"})
            )
        return httpx.Response(404, json={"detail": f"no route {method} {path}"})

    def _list(self, request: httpx.Request) -> httpx.Response:
        try:
            limit = int(request.url.params.get("limit", "50"))
            start = int(request.url.params.get("cursor", "0"))
        except ValueError:
            return httpx.Response(422, json={"detail": "limit and cursor must be integers"})
        if not 1 <= limit <= 100:
            return httpx.Response(422, json={"detail": "limit must be between 1 and 100"})
        ordered = list(self.products.values())
        items = ordered[start : start + limit]
        more = start + limit < len(ordered)
        return httpx.Response(
            200, json={"items": items, "next_cursor": str(start + limit) if more else None}
        )

    def _create(self, request: httpx.Request, body: Any) -> httpx.Response:
        key = request.headers.get("idempotency-key")
        if key and key in self._idempotency:
            return httpx.Response(
                200,
                json=self.products[self._idempotency[key]],
                headers={"Idempotent-Replayed": "true"},
            )
        errors = _validate(body)
        if errors:
            return httpx.Response(422, json={"detail": errors})
        product_id = self._store(
            {
                "name": body["name"],
                "price": body["price"],
                "currency": body["currency"],
                "tags": body.get("tags", []),
            }
        )
        if key:
            self._idempotency[key] = product_id
        return httpx.Response(201, json=self.products[product_id])


def _validate(body: Any) -> list[dict[str, str]]:
    if not isinstance(body, dict):
        return [{"field": "<body>", "msg": "expected a JSON object"}]
    errors = []
    if not isinstance(body.get("name"), str) or not body["name"].strip():
        errors.append({"field": "name", "msg": "required"})
    try:
        if Decimal(str(body.get("price"))) <= 0:
            errors.append({"field": "price", "msg": "must be positive"})
    except InvalidOperation:
        errors.append({"field": "price", "msg": "must be a decimal string"})
    if body.get("currency") not in CURRENCIES:
        errors.append({"field": "currency", "msg": f"must be one of {sorted(CURRENCIES)}"})
    return errors


def request_counts(server: FakeShopServer) -> Counter[str]:
    return Counter(f"{r.method} {r.path}" for r in server.requests)
