"""Tests for module 08_fastapi_service.

Every test talks to the app through ``TestClient``: real HTTP requests and responses,
handled in-process, with no server and no network. Using ``with TestClient(app)`` also
runs the app's lifespan (startup and shutdown).

FastAPI is an optional extra of this project. Without it, this whole file is skipped:
    pip install -e ".[dev,fastapi]"

Run all:        python -m pytest tests/modules/test_08_fastapi_service.py
Run one lesson: python -m pytest tests/modules/test_08_fastapi_service.py -k dependency_injection
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import httpx
import pytest

pytest.importorskip("fastapi", reason='needs the fastapi extra: pip install -e ".[dev,fastapi]"')

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "08_fastapi_service" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"web_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # pydantic and FastAPI need the module registered
    spec.loader.exec_module(module)
    return module


first = load_lesson("first_endpoints")
errors = load_lesson("validation_and_errors")
di = load_lesson("dependency_injection")
structure = load_lesson("routers_and_structure")
background = load_lesson("async_endpoints_and_background")
practice = load_lesson("service_in_practice")

TestClient = first.TestClient  # fastapi.testclient.TestClient, via a lesson (keeps imports simple)


# --- 1. first endpoints ---------------------------------------------------------------


@pytest.fixture
def notes() -> Iterator[Any]:
    first.reset_storage()  # lesson 1 uses a module-level dict, so reset it around each test
    yield TestClient(first.app)
    first.reset_storage()


def test_first_endpoints_crud_round_trip(notes: Any) -> None:
    created = notes.post("/notes", json={"title": "Milk", "tags": ["home"]})
    assert created.status_code == 201
    assert created.json() == {"id": 1, "title": "Milk", "body": "", "tags": ["home"]}

    assert notes.get("/notes/1").json()["title"] == "Milk"
    replaced = notes.put("/notes/1", json={"title": "Oat milk"})
    assert replaced.json() == {"id": 1, "title": "Oat milk", "body": "", "tags": []}

    deleted = notes.delete("/notes/1")
    assert (deleted.status_code, deleted.content) == (204, b"")
    assert notes.get("/notes/1").status_code == 404


def test_first_endpoints_query_parameters_filter_and_limit(notes: Any) -> None:
    for title, tag in [("a", "work"), ("b", "home"), ("c", "work")]:
        notes.post("/notes", json={"title": title, "tags": [tag]})
    assert [n["title"] for n in notes.get("/notes", params={"tag": "work"}).json()] == ["a", "c"]
    assert len(notes.get("/notes", params={"limit": 2}).json()) == 2


@pytest.mark.parametrize(
    ("method", "url", "body", "loc"),
    [
        ("GET", "/notes/abc", None, ["path", "note_id"]),
        ("GET", "/notes/0", None, ["path", "note_id"]),  # Path(ge=1)
        ("GET", "/notes?limit=101", None, ["query", "limit"]),  # Query(le=100)
        ("POST", "/notes", {"title": ""}, ["body", "title"]),
        ("POST", "/notes", {"body": "no title"}, ["body", "title"]),
    ],
)
def test_first_endpoints_rejects_invalid_input_with_422(
    notes: Any, method: str, url: str, body: Any, loc: list[str]
) -> None:
    response = notes.request(method, url, json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == loc


def test_first_endpoints_unknown_note_is_404(notes: Any) -> None:
    for method in ("GET", "PUT", "DELETE"):
        response = notes.request(method, "/notes/42", json={"title": "x"})
        assert response.status_code == 404
        assert response.json() == {"detail": "note 42 not found"}


def test_first_endpoints_openapi_documents_the_routes() -> None:
    schema = first.app.openapi()
    assert set(schema["paths"]["/notes/{note_id}"]) == {"get", "put", "delete"}
    assert "NoteIn" in schema["components"]["schemas"]


# --- 2. validation and errors ---------------------------------------------------------

GOOD_USER = {
    "username": "ada",
    "email": "ada@example.com",
    "password": "analytical1",  # pragma: allowlist secret
}


@pytest.fixture
def users() -> Iterator[Any]:
    errors.USERS.clear()
    yield TestClient(errors.app, raise_server_exceptions=False)
    errors.USERS.clear()


def assert_problem(response: Any, status: int, title: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert {"type", "title", "status", "detail", "instance"} <= set(body)
    assert (body["status"], body["title"]) == (status, title)
    return body


def test_validation_and_errors_response_model_hides_secrets(users: Any) -> None:
    response = users.post("/users", json=GOOD_USER)
    assert response.status_code == 201
    assert set(response.json()) == {"username", "email", "display_name", "created_at"}
    assert "password_hash" in errors.USERS["ada"].model_dump()  # stored, but never sent
    assert "password" not in users.get("/users/ada").text


def test_validation_and_errors_domain_errors_become_problems(users: Any) -> None:
    users.post("/users", json=GOOD_USER)
    body = assert_problem(users.post("/users", json=GOOD_USER), 409, "Username taken")
    assert body["instance"] == "/users"
    assert_problem(users.get("/users/nobody"), 404, "User not found")


@pytest.mark.parametrize(
    ("change", "field", "error_type"),
    [
        ({"username": "Ada!"}, "username", "string_pattern_mismatch"),
        ({"email": "not-an-email"}, "email", "string_pattern_mismatch"),
        ({"password": "short"}, "password", "too_short"),  # pragma: allowlist secret
        ({"password": "nodigitshere"}, "password", "value_error"),  # pragma: allowlist secret
        ({"emial": "typo@example.com"}, "emial", "extra_forbidden"),
    ],
)
def test_validation_and_errors_validation_problems_list_each_field(
    users: Any, change: dict[str, str], field: str, error_type: str
) -> None:
    body = assert_problem(users.post("/users", json=GOOD_USER | change), 422, "Validation failed")
    assert {"loc": ["body", field], "type": error_type} in [
        {"loc": e["loc"], "type": e["type"]} for e in body["errors"]
    ]


def test_validation_and_errors_never_echo_the_submitted_password(users: Any) -> None:
    response = users.post(
        "/users", json=GOOD_USER | {"password": "abc"}
    )  # pragma: allowlist secret
    assert response.status_code == 422
    assert "abc" not in response.text
    assert all("input" not in e for e in response.json()["errors"])


def test_validation_and_errors_crash_is_logged_but_not_leaked(
    users: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger=errors.logger.name):
        response = users.get("/crash")
    body = assert_problem(response, 500, "Internal server error")
    assert "hunter2" not in response.text and "Traceback" not in response.text
    assert "hunter2" in caplog.text  # the details are in the server's logs
    assert body["detail"].startswith("something went wrong")


def test_validation_and_errors_openapi_documents_error_responses() -> None:
    responses = errors.app.openapi()["paths"]["/users"]["post"]["responses"]
    assert {"201", "409", "422"} <= set(responses)


# --- 3. dependency injection ----------------------------------------------------------

ALICE = {"X-API-Key": "key-alice"}


@pytest.fixture
def books() -> Iterator[Any]:
    repo = di.InMemoryBookRepository()
    di.app.dependency_overrides[di.get_repository] = lambda: repo  # a fresh repo per test
    di.TRANSACTION_LOG.clear()
    yield TestClient(di.app)
    di.app.dependency_overrides.clear()  # never leak overrides into other tests
    di.TRANSACTION_LOG.clear()


def test_dependency_injection_requires_an_api_key(books: Any) -> None:
    for headers in ({}, {"X-API-Key": "wrong"}):
        response = books.post("/books", json={"title": "Dune"}, headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "ApiKey"
    assert di.TRANSACTION_LOG == []  # rejected before the unit of work even began


def test_dependency_injection_records_the_owner_from_the_key(books: Any) -> None:
    response = books.post("/books", json={"title": "Dune"}, headers={"X-API-Key": "key-bob"})
    assert response.json() == {"id": 1, "title": "Dune", "owner": "bob"}


def test_dependency_injection_unit_of_work_commits_or_rolls_back(books: Any) -> None:
    assert books.post("/books", json={"title": "Dune"}, headers=ALICE).status_code == 201
    assert books.post("/books", json={"title": "Dune"}, headers=ALICE).status_code == 409
    assert di.TRANSACTION_LOG == ["begin", "commit", "begin", "rollback"]


def test_dependency_injection_pagination(books: Any) -> None:
    for title in ("a", "b", "c"):
        books.post("/books", json={"title": title}, headers=ALICE)
    page = books.get("/books", params={"limit": 2, "offset": 1}).json()
    assert [b["title"] for b in page["items"]] == ["b", "c"]
    assert (page["total"], page["limit"], page["offset"]) == (3, 2, 1)
    assert books.get("/books", params={"offset": -1}).status_code == 422


def test_dependency_injection_settings_can_be_overridden(books: Any) -> None:
    di.app.dependency_overrides[di.get_settings] = lambda: di.Settings(max_page_size=2, api_keys={})
    assert books.get("/books", params={"limit": 2}).status_code == 200
    assert books.get("/books", params={"limit": 3}).json() == {"detail": "limit must be <= 2"}
    assert (
        books.post("/books", json={"title": "x"}, headers=ALICE).status_code == 401
    )  # no keys now


def test_dependency_injection_dependency_runs_once_per_request(books: Any) -> None:
    calls: list[str] = []
    real = di.require_api_key

    def counting(
        settings: Annotated[Any, di.Depends(di.get_settings)],
        x_api_key: Annotated[str | None, di.Header()] = None,
    ) -> str:
        calls.append("auth")
        user: str = real(settings, x_api_key)
        return user

    di.app.dependency_overrides[di.require_api_key] = counting
    assert books.get("/me", headers=ALICE).json() == {"user": "alice", "same": "True"}
    assert calls == ["auth"]  # used twice in /me, called once


def test_dependency_injection_settings_getter_is_cached() -> None:
    assert di.get_settings() is di.get_settings()


# --- 4. routers and structure ---------------------------------------------------------


def test_routers_and_structure_lifespan_opens_and_closes_resources() -> None:
    db = structure.FakeDatabase()
    app = structure.create_app(db=db)
    assert not db.connected
    with TestClient(app) as client:
        assert db.connected
        assert client.get("/health/ready").json() == {"status": "ready", "database": "connected"}
    assert db.events == ["connect", "disconnect"]


def test_routers_and_structure_each_app_is_independent() -> None:
    a = structure.create_app(structure.AppSettings(service_name="a"))
    b = structure.create_app(structure.AppSettings(service_name="b"))
    with TestClient(a) as client_a, TestClient(b) as client_b:
        client_a.post("/v1/items", json={"name": "hammer"})
        assert client_a.get("/").json()["service"] == "a"
        assert client_b.get("/v1/items").json() == []  # b's database is separate


def test_routers_and_structure_readiness_fails_without_database() -> None:
    db = structure.FakeDatabase()
    with TestClient(structure.create_app(db=db)) as client:
        db.connected = False  # e.g. the database went away
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert client.get("/health/live").status_code == 200  # still alive: don't restart


def test_routers_and_structure_request_id_is_reused_or_generated() -> None:
    with TestClient(structure.create_app()) as client:
        traced = client.get("/v1/items/7", headers={"X-Request-ID": "trace-123"})
        assert traced.headers["X-Request-ID"] == "trace-123"
        assert "trace-123" in traced.json()["detail"]  # the ContextVar reached the endpoint
        generated = client.get("/health/live").headers["X-Request-ID"]
        assert len(generated) == 12
        assert float(client.get("/").headers["X-Process-Time-Ms"]) >= 0


@pytest.mark.parametrize(
    ("origin", "allowed"), [("http://localhost:3000", True), ("https://evil.test", False)]
)
def test_routers_and_structure_cors_allows_only_configured_origins(
    origin: str, allowed: bool
) -> None:
    with TestClient(structure.create_app()) as client:
        response = client.options(
            "/v1/items", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
        )
    assert (response.headers.get("access-control-allow-origin") == origin) is allowed


def test_routers_and_structure_routes_are_versioned_and_tagged() -> None:
    schema = structure.create_app().openapi()
    assert {"/v1/items", "/v1/items/{item_id}", "/health/live", "/health/ready"} <= set(
        schema["paths"]
    )
    assert schema["paths"]["/v1/items"]["get"]["tags"] == ["items"]


# --- 5. async endpoints and background tasks ------------------------------------------


@pytest.fixture
def gateway() -> Iterator[tuple[Any, Any]]:
    outbox = background.Outbox()
    app = background.create_app(httpx.MockTransport(background.fake_weather_api), outbox=outbox)
    with TestClient(app) as client:
        yield client, outbox


def test_async_endpoints_sync_and_async_run_in_different_threads(gateway: tuple[Any, Any]) -> None:
    client, _ = gateway
    async_thread = client.get("/where/async").json()["thread"]
    sync_thread = client.get("/where/sync").json()["thread"]
    assert async_thread != sync_thread
    assert "worker" in sync_thread.lower()  # def endpoints run in the thread pool


@pytest.mark.parametrize(
    ("city", "status"),
    [("oslo", 200), ("atlantis", 404), ("slowtown", 504), ("brokenville", 502)],
)
def test_async_endpoints_upstream_errors_map_to_gateway_codes(
    gateway: tuple[Any, Any], city: str, status: int
) -> None:
    client, _ = gateway
    assert client.get(f"/weather/{city}").status_code == status


def test_async_endpoints_upstream_unreachable_is_502() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with TestClient(background.create_app(httpx.MockTransport(refuse))) as client:
        response = client.get("/weather/oslo")
    assert response.status_code == 502
    assert "ConnectError" in response.json()["detail"]


def test_async_endpoints_fan_out_reports_each_city(gateway: tuple[Any, Any]) -> None:
    client, _ = gateway
    result = client.get("/weather", params={"city": ["oslo", "lima", "atlantis"]}).json()
    assert result["oslo"]["condition"] == "snow"
    assert result["lima"]["temperature_c"] == 19.0
    assert result["atlantis"] == "unavailable: CityNotFound"
    assert client.get("/weather").status_code == 422  # at least one city is required


def test_async_endpoints_background_task_runs_after_the_response(gateway: tuple[Any, Any]) -> None:
    client, outbox = gateway
    response = client.post("/signups", json={"name": "Ada", "email": "ada@example.com"})
    assert response.status_code == 202
    assert outbox.sent == ["to ada@example.com: Welcome, Ada!"]
    assert client.post("/signups", json={"name": "X", "email": "nope"}).status_code == 422
    assert len(outbox.sent) == 1  # invalid signups schedule nothing


def test_async_endpoints_shared_client_is_closed_at_shutdown() -> None:
    app = background.create_app(httpx.MockTransport(background.fake_weather_api))
    with TestClient(app):
        http = app.state.weather._http
        assert not http.is_closed
    assert http.is_closed


# --- 6. service in practice -----------------------------------------------------------

ADA = {"X-API-Key": "key-ada"}
LIN = {"X-API-Key": "key-lin"}
ORDER = {"lines": [{"sku": "MUG-0001", "quantity": 2, "unit_price": "8.50"}]}


@pytest.fixture
def orders() -> Any:
    return TestClient(practice.create_app())


def place(
    client: Any, body: dict[str, Any] = ORDER, key: str | None = None, who: dict[str, str] = ADA
) -> Any:
    headers = who | ({"Idempotency-Key": key} if key else {})
    return client.post("/v1/orders", json=body, headers=headers)


def test_service_in_practice_places_an_order_with_exact_money(orders: Any) -> None:
    response = place(orders, {"lines": [{"sku": "MUG-0001", "quantity": 3, "unit_price": "0.10"}]})
    assert response.status_code == 201
    order = response.json()
    assert order["total"] == "0.30"  # Decimal: not 0.30000000000000004
    assert order["status"] == "pending"
    assert response.headers["Location"] == f"/v1/orders/{order['id']}"


def test_service_in_practice_requires_authentication(orders: Any) -> None:
    response = orders.get("/v1/orders")
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["WWW-Authenticate"] == "ApiKey"


def test_service_in_practice_idempotent_retry_returns_the_same_order(orders: Any) -> None:
    first_try = place(orders, key="k1")
    retry = place(orders, key="k1")
    assert (first_try.status_code, retry.status_code) == (201, 200)
    assert retry.headers["Idempotent-Replayed"] == "true"
    assert retry.json()["id"] == first_try.json()["id"]
    assert orders.get("/v1/orders", headers=ADA).json()["total"] == 1


def test_service_in_practice_reused_key_with_different_body_is_rejected(orders: Any) -> None:
    place(orders, key="k1")
    response = place(orders, {**ORDER, "note": "changed"}, key="k1")
    assert response.status_code == 422
    assert response.json()["title"] == "Idempotency key reused"


def test_service_in_practice_keys_are_per_customer(orders: Any) -> None:
    ada_order = place(orders, key="same-key").json()
    lin_order = place(orders, key="same-key", who=LIN).json()
    assert ada_order["id"] != lin_order["id"]


def test_service_in_practice_without_a_key_each_post_creates_an_order(orders: Any) -> None:
    place(orders)
    place(orders)
    assert orders.get("/v1/orders", headers=ADA).json()["total"] == 2


def test_service_in_practice_other_customers_orders_are_invisible(orders: Any) -> None:
    order_id = place(orders).json()["id"]
    assert orders.get(f"/v1/orders/{order_id}", headers=LIN).status_code == 404  # not 403
    assert orders.post(f"/v1/orders/{order_id}/cancel", headers=LIN).status_code == 404
    assert orders.get("/v1/orders", headers=LIN).json()["total"] == 0


def test_service_in_practice_cancel_follows_the_transition_rules(orders: Any) -> None:
    order_id = place(orders).json()["id"]
    assert orders.post(f"/v1/orders/{order_id}/cancel", headers=ADA).json()["status"] == "cancelled"
    again = orders.post(f"/v1/orders/{order_id}/cancel", headers=ADA)
    assert again.status_code == 409
    assert again.json()["detail"] == "cannot go from cancelled to cancelled"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"lines": []}, ["body", "lines"]),
        (
            {"lines": [{"sku": "mug", "quantity": 1, "unit_price": "1"}]},
            ["body", "lines", 0, "sku"],
        ),
        (
            {"lines": [{"sku": "MUG-0001", "quantity": 0, "unit_price": "1"}]},
            ["body", "lines", 0, "quantity"],
        ),
        (
            {"lines": [{"sku": "MUG-0001", "quantity": 1, "unit_price": "1.999"}]},
            ["body", "lines", 0, "unit_price"],
        ),
        ({**ORDER, "discount": "100%"}, ["body", "discount"]),
    ],
)
def test_service_in_practice_rejects_invalid_orders(
    orders: Any, body: dict[str, Any], field: list[Any]
) -> None:
    response = place(orders, body)
    assert response.status_code == 422
    assert field in [e["loc"] for e in response.json()["errors"]]


def test_service_in_practice_pagination_is_capped(orders: Any) -> None:
    for _ in range(3):
        place(orders)
    page = orders.get("/v1/orders", params={"limit": 2, "offset": 1}, headers=ADA).json()
    assert (len(page["items"]), page["total"], page["offset"]) == (2, 3, 1)
    capped = TestClient(practice.create_app(practice.Settings(max_page_size=1)))
    place(capped)
    place(capped)
    assert capped.get("/v1/orders", params={"limit": 50}, headers=ADA).json()["limit"] == 1


async def test_service_in_practice_service_layer_works_without_http() -> None:
    service = practice.OrderService(practice.InMemoryOrderRepository())
    order, replayed = await service.place("cust_x", practice.OrderIn.model_validate(ORDER), "k")
    again, replayed_again = await service.place(
        "cust_x", practice.OrderIn.model_validate(ORDER), "k"
    )
    assert (replayed, replayed_again, again.id) == (False, True, order.id)
    with pytest.raises(practice.NotFound):
        await service.get("someone_else", order.id)


def test_service_in_practice_request_id_header(orders: Any) -> None:
    assert (
        orders.get("/health/live", headers={"X-Request-ID": "abc"}).headers["X-Request-ID"] == "abc"
    )


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "lesson", [first, errors, di, structure, background, practice], ids=lambda m: m.__name__
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
