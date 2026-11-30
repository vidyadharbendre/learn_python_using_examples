"""
Lesson 3 — Dependency Injection with ``Depends``: Settings, Repositories, Auth, Sessions
=========================================================================================

Module 08_fastapi_service · Lesson 3 of 6 · Previous: validation_and_errors.py · Next: routers_and_structure.py

Lessons 1–2 kept data in module-level dicts and checked nothing about the caller. Real
endpoints need things: configuration, a database session, the current user, pagination
settings. FastAPI's **dependency injection** system provides them: you declare what an
endpoint needs as a parameter, ``Depends(get_thing)``, and FastAPI calls ``get_thing``
for every request and passes in the result.

This is the Dependency Inversion Principle from 02_solid, built into the framework.
Endpoints depend on a ``BookRepository`` *Protocol*; which implementation they get is
decided in one place, and **tests swap it** with ``app.dependency_overrides``.

What you will learn
-------------------
- ``Depends`` and the ``Annotated[T, Depends(fn)]`` alias style (``RepoDep``, ``AuthDep``).
- Dependencies that take their own parameters: a ``Pagination`` dependency reads
  ``?limit=&offset=``, and an auth dependency reads the ``X-API-Key`` header.
- **Dependencies of dependencies**: auth needs settings, and FastAPI resolves the chain.
- ``yield`` dependencies for setup/teardown: a unit of work that **commits** if the
  request succeeds and **rolls back** if it raises.
- Per-request caching: a dependency used twice in one request runs once.
- ``app.dependency_overrides[get_repository] = ...`` in tests: no globals to reset.

Key concepts
------------
dependency injection · Depends · Annotated aliases · sub-dependencies · yield
dependencies · unit of work · per-request cache · dependency_overrides

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 02_solid/dependency_inversion.py. 03_testing (fakes).
- The fastapi extra: ``pip install -e ".[dev,fastapi]"``.

How to run
----------
::

    python src/lpe/modules/08_fastapi_service/src/dependency_injection.py
    python src/lpe/modules/08_fastapi_service/src/dependency_injection.py --serve

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k dependency_injection

Try it yourself
---------------
1. Add a ``require_admin`` dependency that builds on ``require_api_key`` and allows only
   the key named ``"admin"``. Use it on ``DELETE /books/{book_id}``.
2. Add a dependency that reads an ``Accept-Language`` header and returns ``"en"`` or
   ``"de"``. Return translated error messages based on it.
3. Write a test that overrides ``get_settings`` to set ``max_page_size=2`` and checks that
   ``?limit=5`` is now rejected. Why is overriding better than editing a global?

Further reading
---------------
- Dependencies:                https://fastapi.tiangolo.com/tutorial/dependencies/
- Dependencies with yield:     https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/
- Testing with overrides:      https://fastapi.tiangolo.com/advanced/testing-dependencies/
- Martin Fowler, "Unit of Work": https://martinfowler.com/eaaCatalog/unitOfWork.html
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

# ======================================================================================
# Settings: one cached object, injectable (and overridable in tests)
# ======================================================================================


class Settings(BaseModel):
    api_keys: dict[str, str] = Field(
        default_factory=lambda: {"key-alice": "alice", "key-bob": "bob"}
    )
    max_page_size: int = 50


@cache  # created once per process (module 05: a cached getter instead of a singleton)
def get_settings() -> Settings:
    return Settings()


SettingsDep = Annotated[Settings, Depends(get_settings)]

# ======================================================================================
# Repository: endpoints depend on the Protocol, not on a concrete class
# ======================================================================================


class Book(BaseModel):
    id: int
    title: str
    owner: str


class BookIn(BaseModel):
    title: str = Field(min_length=1)


class BookRepository(Protocol):
    def list(self, offset: int, limit: int) -> list[Book]: ...
    def add(self, title: str, owner: str) -> Book: ...
    def count(self) -> int: ...


class DuplicateBook(Exception):
    """A domain error: the repository knows nothing about HTTP (lesson 2)."""


class InMemoryBookRepository:
    def __init__(self) -> None:
        self._books: dict[int, Book] = {}

    def list(self, offset: int, limit: int) -> list[Book]:
        return list(self._books.values())[offset : offset + limit]

    def add(self, title: str, owner: str) -> Book:
        if any(b.title == title for b in self._books.values()):
            raise DuplicateBook(f"{title!r} already exists")
        book = Book(id=len(self._books) + 1, title=title, owner=owner)
        self._books[book.id] = book
        return book

    def count(self) -> int:
        return len(self._books)


_default_repository = InMemoryBookRepository()


def get_repository() -> BookRepository:
    """The ONE place that decides which repository endpoints get. Tests override it."""
    return _default_repository


RepoDep = Annotated[BookRepository, Depends(get_repository)]

# ======================================================================================
# A unit of work with yield: setup, hand over, then commit or roll back
# ======================================================================================


@dataclass
class UnitOfWork:
    log: list[str] = field(default_factory=list)

    def begin(self) -> None:
        self.log.append("begin")

    def commit(self) -> None:
        self.log.append("commit")

    def rollback(self) -> None:
        self.log.append("rollback")


TRANSACTION_LOG: list[str] = []  # shared across requests, so the demo and tests can inspect it


def get_unit_of_work() -> Iterator[UnitOfWork]:
    uow = UnitOfWork(TRANSACTION_LOG)
    uow.begin()
    try:
        yield uow  # <- the endpoint runs here
    except Exception:
        uow.rollback()
        raise  # re-raise, so FastAPI still turns it into the right error response
    else:
        uow.commit()


UnitOfWorkDep = Annotated[UnitOfWork, Depends(get_unit_of_work)]

# ======================================================================================
# Dependencies with their own parameters: pagination and auth
# ======================================================================================


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


def get_pagination(
    settings: SettingsDep,  # a dependency can depend on other dependencies
    limit: Annotated[int, Query(ge=1)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Pagination:
    if limit > settings.max_page_size:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"limit must be <= {settings.max_page_size}"
        )
    return Pagination(limit, offset)


def require_api_key(
    settings: SettingsDep,
    x_api_key: Annotated[str | None, Header(description="your API key")] = None,  # reads X-API-Key
) -> str:
    """Returns the caller's user name, or rejects the request with 401."""
    if x_api_key is None or x_api_key not in settings.api_keys:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing or invalid API key",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return settings.api_keys[x_api_key]


PageDep = Annotated[Pagination, Depends(get_pagination)]
UserDep = Annotated[str, Depends(require_api_key)]

# ======================================================================================
# Endpoints: each one just declares what it needs
# ======================================================================================

app = FastAPI(title="Books API (dependency injection)", version="0.1.0")


class BookPage(BaseModel):
    items: list[Book]
    total: int
    limit: int
    offset: int


@app.get("/books")
def list_books(repo: RepoDep, page: PageDep) -> BookPage:
    return BookPage(
        items=repo.list(page.offset, page.limit),
        total=repo.count(),
        limit=page.limit,
        offset=page.offset,
    )


@app.post("/books", status_code=status.HTTP_201_CREATED)
def add_book(data: BookIn, repo: RepoDep, user: UserDep, uow: UnitOfWorkDep) -> Book:
    try:
        return repo.add(data.title, owner=user)
    except DuplicateBook as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err  # -> uow rolls back


@app.get("/me")
def whoami(user: UserDep, same_user_again: UserDep) -> dict[str, str]:
    """``require_api_key`` is listed twice but runs ONCE per request (cached)."""
    return {"user": user, "same": str(user == same_user_again)}


def main() -> None:
    TRANSACTION_LOG.clear()
    # Use a fresh repository for the demo, exactly as a test would:
    repo_for_demo = InMemoryBookRepository()
    app.dependency_overrides[get_repository] = lambda: repo_for_demo
    client = TestClient(app)
    alice = {"X-API-Key": "key-alice"}

    def show(label: str, method: str, url: str, **kwargs: object) -> None:
        response = client.request(method, url, **kwargs)  # type: ignore[arg-type]
        print(f"{label:34} -> {response.status_code} {response.json()}")

    show("no API key", "POST", "/books", json={"title": "Dune"})
    show("alice adds Dune", "POST", "/books", json={"title": "Dune"}, headers=alice)
    show(
        "alice adds Dune again (conflict)", "POST", "/books", json={"title": "Dune"}, headers=alice
    )
    show(
        "bob adds Emma", "POST", "/books", json={"title": "Emma"}, headers={"X-API-Key": "key-bob"}
    )
    show("list, page of 1", "GET", "/books?limit=1&offset=1")
    show("limit above the maximum", "GET", "/books?limit=500")
    show("who am I", "GET", "/me", headers=alice)
    print("transactions:", TRANSACTION_LOG)
    app.dependency_overrides.clear()


def serve() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
