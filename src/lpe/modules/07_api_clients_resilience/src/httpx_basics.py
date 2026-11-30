"""
Lesson 1 — HTTP Clients with httpx: Requests, Responses, Timeouts, and Errors
=============================================================================

Module 07_api_clients_resilience · Lesson 1 of 6 · Previous module: 06_asyncio_concurrency · Next: typed_api_client.py

Almost every service talks to other services over HTTP. ``httpx`` is a modern HTTP client
with the same API for sync and async code (lesson 5), sensible timeouts, and
connection pooling. This lesson covers the everyday mechanics, so that the later lessons
can focus on making those calls *reliable*.

To run without the internet, the demo plugs a **fake API** into the client with
``httpx.MockTransport``: a plain function that receives an ``httpx.Request`` and
returns an ``httpx.Response``. Your code under test doesn't know the difference.

What you will learn
-------------------
- ``httpx.Client`` as a long-lived object: ``base_url``, default headers, timeouts, and a
  connection pool reused across requests (create one per service, not one per call).
- GET with query parameters, POST with a JSON body, reading ``status_code``, ``headers``,
  and ``.json()``.
- ``response.raise_for_status()`` and when to check status codes yourself (404 -> None).
- **Timeouts**: ``httpx.Timeout(5.0, connect=2.0)``. httpx's default is 5 seconds;
  never send a request without a timeout, or one dead server can hang your program.
- httpx's **exception hierarchy**: ``HTTPStatusError`` (the server answered with 4xx/5xx)
  vs ``RequestError`` (no usable answer: ``TimeoutException``, ``ConnectError``, ...).
- ``event_hooks`` for logging every request and response in one place.
- ``httpx.MockTransport`` for offline demos and tests (and ``respx``, used in the tests).

Key concepts
------------
HTTP client · base_url · connection pooling · query params · JSON body · status codes ·
raise_for_status · timeouts · HTTPStatusError vs RequestError · event hooks · mock transport

Prerequisites
-------------
- Python 3.11 or newer. Module 04 (JSON and pydantic) helps; 06 for lesson 5.
- httpx (a project dependency): ``python -c "import httpx; print(httpx.__version__)"``.
- Basic HTTP: methods (GET/POST), status codes (2xx ok, 4xx your fault, 5xx theirs), headers.

How to run
----------
::

    python src/lpe/modules/07_api_clients_resilience/src/httpx_basics.py

How to test
-----------
::

    python -m pytest tests/modules/test_07_api_clients_resilience.py -k httpx_basics

Try it yourself
---------------
1. Add ``delete_book(client, book_id) -> bool`` (204 = deleted, 404 = was not there) and
   the matching route in ``make_fake_library_api``.
2. Add a ``"response"`` event hook that records how long each request took
   (``response.elapsed``).
3. Point ``make_client`` at a real public API (for example ``https://httpbin.org``) by
   passing no transport. Try ``/status/503`` and ``/delay/10`` with a 2-second timeout.

Further reading
---------------
- httpx quickstart:        https://www.python-httpx.org/quickstart/
- Clients and pooling:     https://www.python-httpx.org/advanced/clients/
- Timeouts:                https://www.python-httpx.org/advanced/timeouts/
- Exceptions:              https://www.python-httpx.org/exceptions/
- Mock transports:         https://www.python-httpx.org/advanced/transports/#mock-transports
- HTTP status codes (MDN): https://developer.mozilla.org/docs/Web/HTTP/Status
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

BASE_URL = "https://library.example.test"

# ======================================================================================
# A fake API, so the demo runs offline. In tests, ``respx`` plays the same role.
# ======================================================================================

INITIAL_BOOKS: list[dict[str, Any]] = [
    {"id": 1, "title": "Dune", "author": "Frank Herbert"},
    {"id": 2, "title": "Emma", "author": "Jane Austen"},
    {"id": 3, "title": "Persuasion", "author": "Jane Austen"},
]


def make_fake_library_api() -> Callable[[httpx.Request], httpx.Response]:
    """Return a request handler with its OWN copy of the data, so demos and tests
    that create books can't affect each other."""
    books = {book["id"]: dict(book) for book in INITIAL_BOOKS}

    def handler(request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path == "/books" and method == "GET":
            author = request.url.params.get("author")
            found = [b for b in books.values() if author is None or b["author"] == author]
            return httpx.Response(200, json=found)
        if path == "/books" and method == "POST":
            data = json.loads(request.content)
            if not data.get("title"):
                return httpx.Response(422, json={"detail": "title is required"})
            book = {"id": max(books) + 1, **data}
            books[book["id"]] = book
            return httpx.Response(201, json=book, headers={"Location": f"/books/{book['id']}"})
        if path.startswith("/books/") and method == "GET":
            book_id = int(path.rsplit("/", 1)[1])
            if book_id in books:
                return httpx.Response(200, json=books[book_id])
            return httpx.Response(404, json={"detail": "not found"})
        if path == "/slow":
            raise httpx.ReadTimeout("server took too long", request=request)
        if path == "/down":
            raise httpx.ConnectError("connection refused", request=request)
        if path == "/boom":
            return httpx.Response(500, text="Internal Server Error")
        return httpx.Response(404, json={"detail": f"no route for {method} {path}"})

    return handler


# ======================================================================================
# The client: configured once, reused for every request
# ======================================================================================


def make_client(
    transport: httpx.BaseTransport | None = None,
    log: list[str] | None = None,
    base_url: str = BASE_URL,
) -> httpx.Client:
    def log_request(request: httpx.Request) -> None:
        if log is not None:
            log.append(f"--> {request.method} {request.url}")

    def log_response(response: httpx.Response) -> None:
        if log is not None:
            log.append(f"<-- {response.status_code} {response.request.url.path}")

    return httpx.Client(
        base_url=base_url,
        headers={"Accept": "application/json", "User-Agent": "lpe-examples/0.1"},
        timeout=httpx.Timeout(5.0, connect=2.0),  # 5s to read/write, 2s to connect
        transport=transport,  # None = the real network
        event_hooks={"request": [log_request], "response": [log_response]},
    )


def list_books(client: httpx.Client, author: str | None = None) -> list[dict[str, Any]]:
    params = {"author": author} if author else None  # -> /books?author=Jane+Austen
    response = client.get("/books", params=params)
    response.raise_for_status()  # 4xx/5xx -> httpx.HTTPStatusError
    books: list[dict[str, Any]] = response.json()
    return books


def get_book(client: httpx.Client, book_id: int) -> dict[str, Any] | None:
    """A 404 here is an expected answer ("no such book"), not an error."""
    response = client.get(f"/books/{book_id}")
    if response.status_code == httpx.codes.NOT_FOUND:
        return None
    response.raise_for_status()
    book: dict[str, Any] = response.json()
    return book


def create_book(client: httpx.Client, title: str, author: str) -> tuple[dict[str, Any], str]:
    response = client.post("/books", json={"title": title, "author": author})  # sets Content-Type
    response.raise_for_status()
    book: dict[str, Any] = response.json()
    return book, response.headers["Location"]


def describe_failure(client: httpx.Client, path: str) -> str:
    """Shows the two branches of httpx's exception tree."""
    try:
        client.get(path).raise_for_status()
        return "ok"
    except httpx.HTTPStatusError as err:  # the server answered, with an error status
        return f"HTTP {err.response.status_code} from {err.request.url.path}"
    except httpx.TimeoutException:  # no answer in time (a RequestError subclass)
        return "timed out"
    except httpx.RequestError as err:  # DNS, refused connection, TLS, ...
        return f"network error: {type(err).__name__}"


def main() -> None:
    log: list[str] = []
    with make_client(httpx.MockTransport(make_fake_library_api()), log=log) as client:
        print("all books:     ", [b["title"] for b in list_books(client)])
        print("by Austen:     ", [b["title"] for b in list_books(client, author="Jane Austen")])
        print("book 1:        ", get_book(client, 1))
        print("book 999:      ", get_book(client, 999))
        book, location = create_book(client, "Kindred", "Octavia E. Butler")
        print("created:       ", book, "at", location)
        for path in ("/books/1", "/boom", "/slow", "/down"):
            print(f"{path:15}", describe_failure(client, path))
    print("\nrequest log (from event hooks):")
    for line in log:
        print("  ", line)


if __name__ == "__main__":
    main()
