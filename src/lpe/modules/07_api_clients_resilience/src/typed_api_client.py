"""
Lesson 2 — A Typed API Client: Models, Domain Errors, Auth, and Pagination
==========================================================================

Module 07_api_clients_resilience · Lesson 2 of 6 · Previous: httpx_basics.py · Next: retries_with_tenacity.py

In lesson 1, every caller dealt with raw dicts, status codes, and httpx exceptions. Spread
that across a codebase and every file knows the API's quirks. The fix is a **client
class**: one place that knows the URLs, auth, and error codes, and offers typed methods
like ``get_book(1) -> Book``.

This is the **Adapter** pattern from 05_design_patterns, applied to HTTP: the API speaks
JSON and status codes, the rest of your code speaks ``Book`` and ``NotFound``.

What you will learn
-------------------
- **Validate responses with pydantic** (module 04): a renamed or missing field fails
  loudly at the boundary as ``InvalidResponse``, not as a ``KeyError`` three calls later.
- **Domain exceptions**: map 401/404/429/5xx to ``Unauthorized``, ``NotFound``,
  ``RateLimited`` (with ``retry_after``), and ``ServerError``, all subclasses of
  ``ApiError``. Callers catch what they understand; httpx never leaks out.
- **Authentication** with a custom ``httpx.Auth`` class (a bearer token on every request),
  and keeping the token out of reprs and logs.
- **Cursor pagination** as a generator: ``for book in client.iter_books(): ...`` fetches
  pages lazily.
- **Injecting the transport** so tests (and demos) run without a network.
- The client as a context manager, so its connection pool is always closed.

Key concepts
------------
API client · adapter · response validation · domain exceptions · bearer auth · pagination ·
generator · dependency injection · context manager

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 04_pydantic_models. 05_design_patterns/adapter_and_facade.py.
- httpx and pydantic (project dependencies). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/typed_api_client.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k typed_api_client

Try it yourself
---------------
1. Add ``search(query: str) -> list[Book]`` with the matching route in the fake API.
2. The API adds a field ``"isbn"`` to books. What happens with ``extra="ignore"`` (the
   setting here) and with ``extra="forbid"``? Which is right for a *third-party* API?
3. Add a ``Conflict`` exception for HTTP 409 and raise it from ``create_book`` when a
   book with the same title already exists.

Further reading
---------------
- httpx authentication:  https://www.python-httpx.org/advanced/authentication/
- Pagination styles (cursor vs offset): https://www.merge.dev/blog/rest-api-pagination
- Zalando RESTful API guidelines (errors, pagination):
  https://opensource.zalando.com/restful-api-guidelines/
- RFC 9457, problem details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from types import TracebackType
from typing import Any, Self, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

ModelT = TypeVar("ModelT", bound=BaseModel)

# ======================================================================================
# Models: the shapes we expect from the API
# ======================================================================================


class Book(BaseModel):
    # "ignore": a third-party API may add fields at any time; we only rely on these.
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: int
    title: str
    author: str
    year: int | None = None


class NewBook(BaseModel):
    title: str = Field(min_length=1)
    author: str = Field(min_length=1)
    year: int | None = None


class BookPage(BaseModel):
    items: list[Book]
    next_cursor: str | None = None


# ======================================================================================
# Domain exceptions: what callers catch instead of httpx errors
# ======================================================================================


class ApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class Unauthorized(ApiError):
    pass


class NotFound(ApiError):
    pass


class RateLimited(ApiError):
    def __init__(self, message: str, retry_after: float | None) -> None:
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class ServerError(ApiError):
    pass


class InvalidResponse(ApiError):
    """The API answered 2xx, but not with the shape we expected."""


class NetworkError(ApiError):
    """No usable answer at all: timeout, refused connection, DNS failure..."""


# ======================================================================================
# Auth: adds the token to every request
# ======================================================================================


class BearerAuth(httpx.Auth):
    def __init__(self, token: SecretStr) -> None:
        self._token = token  # SecretStr: prints as '**********', so it won't leak in logs

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = f"Bearer {self._token.get_secret_value()}"
        yield request


# ======================================================================================
# The client
# ======================================================================================


def _parse_retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:  # it may also be an HTTP date; treat as unknown here
        return None


class LibraryClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 5.0,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            auth=BearerAuth(SecretStr(token)),
            timeout=timeout,
            headers={"Accept": "application/json"},
            transport=transport,
        )

    # --- lifecycle --------------------------------------------------------------------

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # --- one place that turns HTTP into domain results --------------------------------

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.RequestError as err:
            raise NetworkError(f"{method} {path}: {type(err).__name__}: {err}") from err
        if response.is_success:
            return response
        raise self._error_for(response)

    @staticmethod
    def _error_for(response: httpx.Response) -> ApiError:
        status = response.status_code
        try:
            detail = str(response.json().get("detail", response.text))
        except (ValueError, AttributeError):
            detail = response.text
        where = f"{response.request.method} {response.request.url.path}"
        if status == 401:
            return Unauthorized(f"{where}: {detail}", status)
        if status == 404:
            return NotFound(f"{where}: {detail}", status)
        if status == 429:
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            return RateLimited(f"{where}: rate limited", retry_after)
        if status >= 500:
            return ServerError(f"{where}: {status} {detail}", status)
        return ApiError(f"{where}: {status} {detail}", status)

    @staticmethod
    def _parse(model: type[ModelT], response: httpx.Response) -> ModelT:
        try:
            return model.model_validate_json(response.content)
        except ValidationError as err:
            where = response.request.url.path
            raise InvalidResponse(
                f"{where}: unexpected response shape: {err.error_count()} errors"
            ) from err

    # --- the public, typed API ---------------------------------------------------------

    def get_book(self, book_id: int) -> Book:
        return self._parse(Book, self._request("GET", f"/books/{book_id}"))

    def create_book(self, new_book: NewBook) -> Book:
        response = self._request("POST", "/books", json=new_book.model_dump(exclude_none=True))
        return self._parse(Book, response)

    def list_page(self, cursor: str | None = None, page_size: int = 2) -> BookPage:
        params: dict[str, str | int] = {"limit": page_size}
        if cursor:
            params["cursor"] = cursor
        return self._parse(BookPage, self._request("GET", "/books", params=params))

    def iter_books(self, page_size: int = 2) -> Iterator[Book]:
        """Every book, one page request at a time, only as fast as the caller consumes."""
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            page = self.list_page(cursor, page_size)
            yield from page.items
            if page.next_cursor is None:
                return
            if page.next_cursor in seen:  # a buggy API must not trap us in an endless loop
                raise InvalidResponse(f"pagination loop: cursor {page.next_cursor!r} repeated")
            seen.add(page.next_cursor)
            cursor = page.next_cursor


# ======================================================================================
# A fake API for the demo (the tests use respx instead)
# ======================================================================================

DEMO_TOKEN = "demo-token"  # a placeholder for the fake API, not a real credential
_CATALOG = [
    {"id": i, "title": title, "author": author, "year": year, "isbn": f"978-{i:04d}"}
    for i, (title, author, year) in enumerate(
        [
            ("Dune", "Frank Herbert", 1965),
            ("Emma", "Jane Austen", 1815),
            ("Kindred", "Octavia E. Butler", 1979),
            ("Beloved", "Toni Morrison", 1987),
            ("Ubik", "Philip K. Dick", 1969),
        ],
        start=1,
    )
]


def fake_library_api(request: httpx.Request) -> httpx.Response:
    if request.headers.get("Authorization") != f"Bearer {DEMO_TOKEN}":
        return httpx.Response(401, json={"detail": "invalid token"})
    path = request.url.path
    if path == "/books" and request.method == "GET":
        start = int(request.url.params.get("cursor", "0"))
        limit = int(request.url.params.get("limit", "2"))
        items = _CATALOG[start : start + limit]
        more = start + limit < len(_CATALOG)
        return httpx.Response(
            200, json={"items": items, "next_cursor": str(start + limit) if more else None}
        )
    if path == "/books" and request.method == "POST":
        book = {"id": len(_CATALOG) + 1, **json.loads(request.content)}
        return httpx.Response(201, json=book)
    if path == "/books/42":
        return httpx.Response(429, headers={"Retry-After": "2"}, json={"detail": "slow down"})
    if path == "/books/99":
        return httpx.Response(200, json={"id": "not-a-number", "name": "?"})  # broken data
    if path == "/books/500":
        return httpx.Response(503, json={"detail": "maintenance"})
    if path.startswith("/books/"):
        book_id = int(path.rsplit("/", 1)[1])
        for book in _CATALOG:
            if book["id"] == book_id:
                return httpx.Response(200, json=book)
    return httpx.Response(404, json={"detail": "not found"})


def main() -> None:
    transport = httpx.MockTransport(fake_library_api)
    with LibraryClient("https://library.example.test", DEMO_TOKEN, transport=transport) as client:
        print("book 1:   ", client.get_book(1))
        print("all books:", [book.title for book in client.iter_books(page_size=2)])
        print("created:  ", client.create_book(NewBook(title="Piranesi", author="Susanna Clarke")))
        for book_id in (7, 42, 99, 500):
            try:
                client.get_book(book_id)
            except RateLimited as err:
                print(
                    f"book {book_id:3}: {type(err).__name__}: {err} (retry after {err.retry_after}s)"
                )
            except ApiError as err:
                print(f"book {book_id:3}: {type(err).__name__}: {err}")

    with LibraryClient("https://library.example.test", "wrong", transport=transport) as client:
        try:
            client.get_book(1)
        except Unauthorized as err:
            print("bad token:", type(err).__name__, err)


if __name__ == "__main__":
    main()
