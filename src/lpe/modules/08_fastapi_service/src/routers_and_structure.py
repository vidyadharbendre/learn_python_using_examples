"""
Lesson 4 — Structuring a Service: Routers, an App Factory, Lifespan, and Middleware
====================================================================================

Module 08_fastapi_service · Lesson 4 of 6 · Previous: dependency_injection.py · Next: async_endpoints_and_background.py

A single ``app = FastAPI()`` at module level with 40 endpoints becomes hard to read,
hard to test, and impossible to configure differently for tests and production. Real
services are organised around four ideas:

- **Routers** (``APIRouter``): group related endpoints (``/v1/items``, ``/health``) with
  their own prefix and docs tags, then ``include_router`` them into the app.
- An **app factory**, ``create_app(settings)``: build a *new* app per call, so each test
  gets a fresh, independently configured app (no shared global state).
- **Lifespan**: code that runs once at startup (connect to the database, create HTTP
  clients) and once at shutdown (close them), with resources stored on ``app.state``.
- **Middleware**: code that wraps *every* request: request IDs, timing, CORS.

What you will learn
-------------------
- ``APIRouter(prefix=..., tags=[...])`` and versioned paths (``/v1/...``).
- ``create_app(settings)`` and why it beats a module-level ``app`` for testing.
- ``lifespan=`` with ``@asynccontextmanager``: everything before ``yield`` is startup.
  (Starlette 1.x removed the old ``on_startup``/``on_shutdown`` hooks; use lifespan.)
- ``request.app.state`` for shared resources, read through a dependency.
- ``@app.middleware("http")``: add ``X-Request-ID`` and ``X-Process-Time-Ms`` to every
  response, reusing the caller's request ID when one is sent (for tracing across services).
- A ``ContextVar`` holding the request ID, so any code (like log lines) can read it
  without passing it around.
- Liveness vs readiness health checks, and ``CORSMiddleware`` configured from settings.

Key concepts
------------
APIRouter · app factory · lifespan · app.state · middleware · request ID · ContextVar ·
CORS · liveness vs readiness · API versioning

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 06_asyncio_concurrency/async_patterns.py
  (``asynccontextmanager``).
- The fastapi extra: ``pip install -e ".[dev,fastapi]"``.

How to run
----------
::

    python src/lpe/modules/08_fastapi_service/src/routers_and_structure.py
    python src/lpe/modules/08_fastapi_service/src/routers_and_structure.py --serve

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k routers_and_structure

Try it yourself
---------------
1. Add a ``/v2/items`` router whose items have an extra ``price`` field, while ``/v1``
   keeps working unchanged. Why do public APIs version their paths at all?
2. Make readiness fail (503) while ``app.state.db`` is disconnected, and write a test.
3. Log every request as one line, ``request_id method path status ms``, using the
   ``ContextVar`` (module 11_observability goes much further).

Further reading
---------------
- Bigger applications (routers): https://fastapi.tiangolo.com/tutorial/bigger-applications/
- Lifespan events:  https://fastapi.tiangolo.com/advanced/events/
- Middleware:       https://fastapi.tiangolo.com/tutorial/middleware/
- CORS:             https://fastapi.tiangolo.com/tutorial/cors/
- contextvars:      https://docs.python.org/3/library/contextvars.html
- Kubernetes liveness and readiness probes:
  https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
"""

from __future__ import annotations

import sys
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

# ======================================================================================
# Settings and a fake database (a resource with a lifecycle)
# ======================================================================================


class AppSettings(BaseModel):
    service_name: str = "inventory"
    version: str = "1.4.2"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])


@dataclass
class FakeDatabase:
    """Stands in for a connection pool: it must be opened at startup and closed at shutdown."""

    connected: bool = False
    items: dict[int, str] = field(default_factory=dict)
    events: list[str] = field(default_factory=list)

    async def connect(self) -> None:
        self.connected = True
        self.events.append("connect")

    async def disconnect(self) -> None:
        self.connected = False
        self.events.append("disconnect")


request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def get_db(request: Request) -> FakeDatabase:
    """Resources live on app.state; endpoints get them through a dependency."""
    db: FakeDatabase = request.app.state.db
    return db


DbDep = Annotated[FakeDatabase, Depends(get_db)]

# ======================================================================================
# Routers: endpoints grouped by topic. They don't know which app they'll be part of.
# ======================================================================================

health_router = APIRouter(prefix="/health", tags=["health"])


@health_router.get("/live")
def liveness() -> dict[str, str]:
    """'Is the process running?' Never checks dependencies: a restart wouldn't fix them."""
    return {"status": "alive"}


@health_router.get("/ready")
def readiness(db: DbDep, response: Response) -> dict[str, str]:
    """'Can I serve traffic?' A load balancer stops routing here while this fails."""
    if not db.connected:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not ready", "database": "disconnected"}
    return {"status": "ready", "database": "connected"}


class Item(BaseModel):
    id: int
    name: str


class ItemIn(BaseModel):
    name: str = Field(min_length=1)


items_router = APIRouter(prefix="/items", tags=["items"])


@items_router.get("")
def list_items(db: DbDep) -> list[Item]:
    return [Item(id=i, name=n) for i, n in db.items.items()]


@items_router.post("", status_code=status.HTTP_201_CREATED)
def create_item(data: ItemIn, db: DbDep) -> Item:
    new_id = max(db.items, default=0) + 1
    db.items[new_id] = data.name
    return Item(id=new_id, name=data.name)


@items_router.get("/{item_id}")
def get_item(item_id: int, db: DbDep) -> Item:
    if item_id not in db.items:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"item {item_id} not found (request {request_id_var.get()})"
        )
    return Item(id=item_id, name=db.items[item_id])


v1_router = APIRouter(prefix="/v1")
v1_router.include_router(items_router)  # -> /v1/items, /v1/items/{item_id}

# ======================================================================================
# The app factory
# ======================================================================================


def create_app(settings: AppSettings | None = None, db: FakeDatabase | None = None) -> FastAPI:
    settings = settings or AppSettings()
    database = db or FakeDatabase()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        await database.connect()  # startup: runs before the first request
        app.state.db = database
        yield  # the app serves requests while we're paused here
        await database.disconnect()  # shutdown: runs after the last request

    app = FastAPI(title=settings.service_name, version=settings.version, lifespan=lifespan)

    @app.middleware("http")
    async def request_id_and_timing(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = request_id_var.set(request_id)  # visible to all code handling this request
        start = time.perf_counter()
        try:
            response = await call_next(request)  # everything else happens in here
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.2f}"
        return response

    app.add_middleware(
        CORSMiddleware,  # lets the listed browser origins call this API
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    @app.get("/", tags=["meta"])
    def info() -> dict[str, str]:
        return {"service": settings.service_name, "version": settings.version}

    app.include_router(health_router)
    app.include_router(v1_router)
    return app


def main() -> None:
    db = FakeDatabase()
    app = create_app(AppSettings(service_name="inventory-demo"), db=db)
    print("before startup, connected =", db.connected)
    with TestClient(app) as client:  # `with` runs the lifespan: startup now, shutdown at the end
        print("after startup,  connected =", db.connected)
        for method, url, kwargs in [
            ("GET", "/", {}),
            ("GET", "/health/live", {}),
            ("GET", "/health/ready", {}),
            ("POST", "/v1/items", {"json": {"name": "hammer"}}),
            ("GET", "/v1/items", {}),
            ("GET", "/v1/items/99", {"headers": {"X-Request-ID": "trace-abc"}}),
        ]:
            r = client.request(method, url, **kwargs)  # type: ignore[arg-type]
            print(
                f"{method:4} {url:15} -> {r.status_code} {r.json()}  [id={r.headers['X-Request-ID']}]"
            )
        preflight = client.options(
            "/v1/items",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
        )
        print("CORS preflight allow-origin:", preflight.headers.get("access-control-allow-origin"))
    print("after shutdown, connected =", db.connected, "| events:", db.events)
    print("paths in the OpenAPI docs:", sorted(app.openapi()["paths"]))


def serve() -> None:
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
