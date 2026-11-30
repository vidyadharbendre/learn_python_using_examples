"""
Lesson 6 — A Service in Practice: An Orders API, End to End
===========================================================

Module 08_fastapi_service · Lesson 6 of 6 · Previous: async_endpoints_and_background.py · Next module: 09_data_ingestion_pipeline

This lesson builds a small but production-shaped **orders service**, combining everything
in the module (and much of the course):

=============================================  ===========================================
Requirement                                    How
=============================================  ===========================================
Every caller is authenticated                  API key -> customer (lesson 3)
Customers see only their own orders            ownership check; others' orders are a 404
Inputs are strict, money is exact              pydantic models, ``Decimal`` (module 04)
Status changes follow rules                    a transition table (05 lesson 6)
Retried POSTs don't create duplicate orders    ``Idempotency-Key`` header (07 lesson 3)
Lists are paginated                            a generic ``Page[Order]`` response model
One error format                               Problem Details handlers (lesson 2)
Swappable storage                              ``OrderRepository`` Protocol, async (lesson 3)
Fresh, configurable app per test               ``create_app(settings, repository)`` (lesson 4)
Traceable requests                             ``X-Request-ID`` middleware (lesson 4)
=============================================  ===========================================

What you will learn
-------------------
- How the layers fit: **HTTP** (routes, status codes) -> **service** (business rules,
  no HTTP) -> **repository** (storage). Each is testable on its own.
- Implementing idempotency on the server side: remember (customer, key) -> request
  fingerprint + result; replay the result for an identical retry, reject a reused key
  with a different body.
- Returning 404, not 403, for other customers' orders, so IDs can't be probed.
- A generic pydantic model, ``Page[T]``, for consistent paginated responses.

Key concepts
------------
layered architecture · authentication vs authorization · resource ownership ·
idempotency keys · request fingerprint · state transitions · pagination · Problem Details

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5. Modules 04, 05 (lesson 6), and 07 (lesson 3).
- The fastapi extra: ``pip install -e ".[dev,fastapi]"``.

How to run
----------
::

    python src/lpe/modules/08_fastapi_service/src/service_in_practice.py
    python src/lpe/modules/08_fastapi_service/src/service_in_practice.py --serve
    # then, in another terminal:
    curl -s -H 'X-API-Key: key-ada' http://127.0.0.1:8000/v1/orders

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k service_in_practice

Try it yourself
---------------
1. Add ``POST /v1/orders/{order_id}/pay`` (PENDING -> PAID). Which layers change?
2. Expire idempotency records after 24 hours (inject a clock, as in module 07).
3. Write a ``SqliteOrderRepository`` that implements ``OrderRepository`` with the standard
   ``sqlite3`` module, and run the same tests against it (module 10 covers storage).
4. Add an ``ETag`` header to ``GET /v1/orders/{order_id}`` and support ``If-None-Match``.

Further reading
---------------
- FastAPI, "Bigger Applications": https://fastapi.tiangolo.com/tutorial/bigger-applications/
- IETF draft, the Idempotency-Key HTTP header:
  https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/
- OWASP API1:2023, Broken Object Level Authorization:
  https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/
- Zalando RESTful API guidelines: https://opensource.zalando.com/restful-api-guidelines/
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Generic, Protocol, TypeVar

from fastapi import Depends, FastAPI, Header, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

# ======================================================================================
# Models
# ======================================================================================


class OrderStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"
    SHIPPED = "shipped"
    CANCELLED = "cancelled"


ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset({OrderStatus.PAID, OrderStatus.CANCELLED}),
    OrderStatus.PAID: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELLED}),
    OrderStatus.SHIPPED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


class OrderLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(pattern=r"^[A-Z]{3}-\d{4}$", examples=["MUG-0001"])
    quantity: int = Field(ge=1, le=100)
    unit_price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[OrderLineIn] = Field(min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=200)


class Order(BaseModel):
    id: str
    customer_id: str
    lines: list[OrderLineIn]
    note: str | None
    total: Decimal  # serialized as a JSON string ("12.50"), so no precision is lost
    status: OrderStatus
    created_at: datetime


class Page(BaseModel, Generic[T]):
    """One shape for every paginated list in the API."""

    items: list[T]
    total: int
    limit: int
    offset: int


class Settings(BaseModel):
    service_name: str = "orders"
    api_keys: dict[str, str] = Field(
        default_factory=lambda: {"key-ada": "cust_ada", "key-lin": "cust_lin"}
    )
    max_page_size: int = 50


# ======================================================================================
# Domain errors (no HTTP here; the handlers translate them)
# ======================================================================================


class DomainError(Exception):
    status_code = 400
    title = "Bad request"


class NotFound(DomainError):
    status_code = 404
    title = "Not found"


class Unauthenticated(DomainError):
    status_code = 401
    title = "Unauthenticated"


class InvalidTransition(DomainError):
    status_code = 409
    title = "Invalid state transition"


class IdempotencyConflict(DomainError):
    status_code = 422
    title = "Idempotency key reused"


# ======================================================================================
# Repository: storage behind a Protocol
# ======================================================================================


class OrderRepository(Protocol):
    async def add(self, order: Order) -> None: ...
    async def get(self, order_id: str) -> Order | None: ...
    async def save(self, order: Order) -> None: ...
    async def list_for(
        self, customer_id: str, offset: int, limit: int
    ) -> tuple[list[Order], int]: ...


class InMemoryOrderRepository:
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}

    async def add(self, order: Order) -> None:
        self._orders[order.id] = order

    async def get(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    async def save(self, order: Order) -> None:
        self._orders[order.id] = order

    async def list_for(self, customer_id: str, offset: int, limit: int) -> tuple[list[Order], int]:
        mine = sorted(
            (o for o in self._orders.values() if o.customer_id == customer_id),
            key=lambda o: o.created_at,
        )
        return mine[offset : offset + limit], len(mine)


# ======================================================================================
# Service layer: business rules, independent of HTTP and of storage
# ======================================================================================


class OrderService:
    def __init__(self, repository: OrderRepository) -> None:
        self._repo = repository
        # (customer, idempotency key) -> (request fingerprint, order id)
        self._idempotency: dict[tuple[str, str], tuple[str, str]] = {}
        self._lock = asyncio.Lock()  # two identical retries arriving together must not both create

    @staticmethod
    def _fingerprint(data: OrderIn) -> str:
        return hashlib.sha256(data.model_dump_json().encode()).hexdigest()

    async def place(
        self, customer_id: str, data: OrderIn, idempotency_key: str | None
    ) -> tuple[Order, bool]:
        """Returns (order, replayed). ``replayed`` is True for an identical retry."""
        async with self._lock:
            if idempotency_key is not None:
                seen = self._idempotency.get((customer_id, idempotency_key))
                if seen is not None:
                    fingerprint, order_id = seen
                    if fingerprint != self._fingerprint(data):
                        raise IdempotencyConflict(
                            "this Idempotency-Key was already used with a different request"
                        )
                    existing = await self._repo.get(order_id)
                    assert existing is not None
                    return existing, True

            order = Order(
                id=f"ord_{uuid.uuid4().hex[:10]}",
                customer_id=customer_id,
                lines=data.lines,
                note=data.note,
                total=sum((line.unit_price * line.quantity for line in data.lines), Decimal("0")),
                status=OrderStatus.PENDING,
                created_at=datetime.now(UTC),
            )
            await self._repo.add(order)
            if idempotency_key is not None:
                self._idempotency[(customer_id, idempotency_key)] = (
                    self._fingerprint(data),
                    order.id,
                )
            return order, False

    async def get(self, customer_id: str, order_id: str) -> Order:
        order = await self._repo.get(order_id)
        if order is None or order.customer_id != customer_id:
            # Same answer for "doesn't exist" and "not yours": IDs can't be probed.
            raise NotFound(f"order {order_id!r} not found")
        return order

    async def transition(self, customer_id: str, order_id: str, new_status: OrderStatus) -> Order:
        order = await self.get(customer_id, order_id)
        if new_status not in ALLOWED_TRANSITIONS[order.status]:
            raise InvalidTransition(f"cannot go from {order.status} to {new_status}")
        updated = order.model_copy(update={"status": new_status})
        await self._repo.save(updated)
        return updated

    async def list_for(self, customer_id: str, offset: int, limit: int) -> Page[Order]:
        items, total = await self._repo.list_for(customer_id, offset, limit)
        return Page[Order](items=items, total=total, limit=limit, offset=offset)


# ======================================================================================
# HTTP layer
# ======================================================================================


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_service(request: Request) -> OrderService:
    service: OrderService = request.app.state.service
    return service


SettingsDep = Annotated[Settings, Depends(get_settings)]
ServiceDep = Annotated[OrderService, Depends(get_service)]


def current_customer(
    settings: SettingsDep, x_api_key: Annotated[str | None, Header()] = None
) -> str:
    if x_api_key is None or x_api_key not in settings.api_keys:
        raise Unauthenticated("send a valid X-API-Key header")
    return settings.api_keys[x_api_key]


CustomerDep = Annotated[str, Depends(current_customer)]


def _problem(
    request: Request, status_code: int, title: str, detail: str, **extra: Any
) -> JSONResponse:
    body = {
        "type": "about:blank",
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": request.url.path,
    }
    return JSONResponse(
        body | extra, status_code=status_code, media_type="application/problem+json"
    )


def create_app(
    settings: Settings | None = None, repository: OrderRepository | None = None
) -> FastAPI:
    app = FastAPI(title="Orders API", version="1.0.0")
    app.state.settings = settings or Settings()
    app.state.service = OrderService(repository or InMemoryOrderRepository())

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        response = _problem(request, exc.status_code, exc.title, str(exc))
        if isinstance(exc, Unauthenticated):
            response.headers["WWW-Authenticate"] = "ApiKey"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _problem(
            request, 422, "Validation failed", f"{len(errors)} field(s) are invalid", errors=errors
        )

    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Request-ID"] = (
            request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        )
        return response

    @app.get("/health/live", tags=["health"])
    def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/v1/orders", tags=["orders"])
    async def list_orders(
        customer: CustomerDep,
        service: ServiceDep,
        settings: SettingsDep,
        limit: Annotated[int, Query(ge=1)] = 10,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> Page[Order]:
        return await service.list_for(customer, offset, min(limit, settings.max_page_size))

    @app.post("/v1/orders", status_code=status.HTTP_201_CREATED, tags=["orders"])
    async def place_order(
        data: OrderIn,
        customer: CustomerDep,
        service: ServiceDep,
        response: Response,
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> Order:
        order, replayed = await service.place(customer, data, idempotency_key)
        if replayed:
            response.status_code = status.HTTP_200_OK  # nothing new was created
            response.headers["Idempotent-Replayed"] = "true"
        response.headers["Location"] = f"/v1/orders/{order.id}"
        return order

    @app.get("/v1/orders/{order_id}", tags=["orders"])
    async def get_order(order_id: str, customer: CustomerDep, service: ServiceDep) -> Order:
        return await service.get(customer, order_id)

    @app.post("/v1/orders/{order_id}/cancel", tags=["orders"])
    async def cancel_order(order_id: str, customer: CustomerDep, service: ServiceDep) -> Order:
        return await service.transition(customer, order_id, OrderStatus.CANCELLED)

    return app


def main() -> None:
    client = TestClient(create_app())
    ada, lin = {"X-API-Key": "key-ada"}, {"X-API-Key": "key-lin"}
    body = {"lines": [{"sku": "MUG-0001", "quantity": 2, "unit_price": "8.50"}], "note": "gift"}

    def show(label: str, r: Any) -> Any:
        data = r.json()
        if r.headers["content-type"] == "application/problem+json":
            summary = f"{data['title']}: {data['detail']}"
        else:
            summary = str({k: data[k] for k in ("id", "total", "status")})
        replay = " (replayed)" if r.headers.get("Idempotent-Replayed") else ""
        print(f"{label:38} -> {r.status_code}{replay} {summary}")
        return data

    show("no API key", client.post("/v1/orders", json=body))
    first = show(
        "ada places an order (with a key)",
        client.post("/v1/orders", json=body, headers=ada | {"Idempotency-Key": "k1"}),
    )
    show(
        "same request retried (same key)",
        client.post("/v1/orders", json=body, headers=ada | {"Idempotency-Key": "k1"}),
    )
    show(
        "same key, different body",
        client.post(
            "/v1/orders", json={**body, "note": "x"}, headers=ada | {"Idempotency-Key": "k1"}
        ),
    )
    show(
        "invalid line",
        client.post(
            "/v1/orders",
            json={"lines": [{"sku": "mug", "quantity": 0, "unit_price": "1"}]},
            headers=ada,
        ),
    )
    show("ada reads her order", client.get(f"/v1/orders/{first['id']}", headers=ada))
    show("lin tries to read ada's order", client.get(f"/v1/orders/{first['id']}", headers=lin))
    show("ada cancels", client.post(f"/v1/orders/{first['id']}/cancel", headers=ada))
    show("ada cancels again", client.post(f"/v1/orders/{first['id']}/cancel", headers=ada))
    page = client.get("/v1/orders?limit=5", headers=ada).json()
    print(
        f"{'ada lists her orders':38} -> total={page['total']}, statuses={[o['status'] for o in page['items']]}"
    )


def serve() -> None:
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
