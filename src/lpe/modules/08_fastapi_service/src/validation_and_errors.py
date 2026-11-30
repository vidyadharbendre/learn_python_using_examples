"""
Lesson 2 — Validation and Errors: Safe Inputs, Safe Outputs, Consistent Error Responses
=======================================================================================

Module 08_fastapi_service · Lesson 2 of 6 · Previous: first_endpoints.py · Next: dependency_injection.py

An API is a contract. Clients need to know exactly what a valid request looks like and
exactly what an error looks like, so their code can handle both. This lesson tightens
both sides of the contract:

- **Inputs**: separate models for what clients send (``UserCreate``) and what you return
  (``UserOut``), so a password can never leak into a response.
- **Errors**: one consistent JSON shape for *every* error, whether it's a validation
  failure, a business rule ("username taken"), or an unexpected crash. This lesson uses
  the standard **Problem Details** format (RFC 9457, ``application/problem+json``).

What you will learn
-------------------
- Input vs output models, and ``response_model`` filtering: fields not in ``UserOut``
  are never sent, even if the object has them.
- ``SecretStr`` for passwords, and why the **default 422 response echoes the input**
  (including passwords!) and how to stop that.
- Raising **domain exceptions** (``UsernameTaken``) in your code and translating them to
  HTTP in one place, with ``@app.exception_handler``. Business code stays HTTP-free.
- Overriding the handler for ``RequestValidationError`` to produce Problem Details.
- A catch-all handler: a crash returns a generic 500, logs the details, and never leaks a
  stack trace to the client.
- Documenting error responses in OpenAPI with ``responses={409: ...}``.

Key concepts
------------
API contract · input/output models · response filtering · 422 Unprocessable Content ·
domain exceptions · exception handlers · Problem Details (RFC 9457) · information leakage

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 04_pydantic_models (validators, ``SecretStr``).
- The fastapi extra: ``pip install -e ".[dev,fastapi]"``.

How to run
----------
::

    python src/lpe/modules/08_fastapi_service/src/validation_and_errors.py
    python src/lpe/modules/08_fastapi_service/src/validation_and_errors.py --serve

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k validation_and_errors

Try it yourself
---------------
1. Comment out the ``RequestValidationError`` handler and POST a user with a short
   password. Find the password in the response. Why is that a problem in production logs?
2. Add ``DELETE /users/{username}`` that raises ``UserNotFound``. How much new
   error-handling code did you write?
3. Add a ``type`` URL per error (e.g. ``https://errors.example.com/username-taken``) and
   document it in ``responses=``. What does it add for API clients?

Further reading
---------------
- Handling errors:            https://fastapi.tiangolo.com/tutorial/handling-errors/
- Response model and filtering: https://fastapi.tiangolo.com/tutorial/response-model/
- Extra models (in/out/db):    https://fastapi.tiangolo.com/tutorial/extra-models/
- RFC 9457, Problem Details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
- OWASP API Security Top 10 (excessive data exposure):
  https://owasp.org/API-Security/
"""

from __future__ import annotations

import hashlib
import logging
import sys
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import FastAPI, Path, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

logger = logging.getLogger(__name__)

Username = Annotated[str, Field(min_length=3, max_length=20, pattern=r"^[a-z0-9_]+$")]

# ======================================================================================
# Input and output models
# ======================================================================================


class UserCreate(BaseModel):
    """What clients SEND. ``extra="forbid"``: a typo like "emial" is an error, not ignored."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: Username
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", examples=["ada@example.com"])
    password: SecretStr = Field(min_length=8)
    display_name: str | None = Field(default=None, max_length=50)

    @field_validator("password")
    @classmethod
    def password_has_a_digit(cls, value: SecretStr) -> SecretStr:
        if not any(ch.isdigit() for ch in value.get_secret_value()):
            raise ValueError("password must contain at least one digit")
        return value


class UserOut(BaseModel):
    """What clients RECEIVE. No password field, so it can't be sent by accident."""

    username: str
    email: str
    display_name: str | None
    created_at: datetime


class StoredUser(UserOut):
    """What the server KEEPS: includes a password hash, which must never leave."""

    password_hash: str


class Problem(BaseModel):
    """RFC 9457 Problem Details: one error shape for the whole API (used in the docs)."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    errors: list[dict[str, Any]] | None = None


# ======================================================================================
# Domain exceptions: raised by business code, which knows nothing about HTTP
# ======================================================================================


class DomainError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    title = "Bad request"


class UsernameTaken(DomainError):
    status_code = status.HTTP_409_CONFLICT
    title = "Username taken"


class UserNotFound(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    title = "User not found"


USERS: dict[str, StoredUser] = {}


def register_user(data: UserCreate) -> StoredUser:
    if data.username in USERS:
        raise UsernameTaken(f"the username {data.username!r} is already registered")
    # Demo only! Real code uses a slow, salted hash (argon2, bcrypt), never plain sha256.
    password_hash = hashlib.sha256(data.password.get_secret_value().encode()).hexdigest()
    user = StoredUser(
        username=data.username,
        email=data.email,
        display_name=data.display_name,
        created_at=datetime.now(UTC),
        password_hash=password_hash,
    )
    USERS[user.username] = user
    return user


def find_user(username: str) -> StoredUser:
    try:
        return USERS[username]
    except KeyError:
        raise UserNotFound(f"no user called {username!r}") from None


# ======================================================================================
# The app, with one error format for everything
# ======================================================================================

app = FastAPI(title="Users API", version="0.1.0")


def problem(
    request: Request, status_code: int, title: str, detail: str, **extra: Any
) -> JSONResponse:
    body = Problem(
        title=title, status=status_code, detail=detail, instance=request.url.path, **extra
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status_code,
        media_type="application/problem+json",
    )


@app.exception_handler(DomainError)
async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
    return problem(request, exc.status_code, exc.title, str(exc))


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Keep loc/msg/type, DROP "input": the default response would echo passwords back.
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return problem(
        request,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Validation failed",
        f"{len(errors)} field(s) are invalid",
        errors=errors,
    )


@app.exception_handler(Exception)
async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "unhandled error on %s %s", request.method, request.url.path
    )  # full detail in logs
    return problem(
        request, 500, "Internal server error", "something went wrong; it has been logged"
    )


@app.post(
    "/users",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,  # filters the StoredUser down to UserOut's fields
    responses={409: {"model": Problem, "description": "Username taken"}},
)
def create_user(data: UserCreate) -> StoredUser:
    return register_user(data)


@app.get("/users/{username}", response_model=UserOut, responses={404: {"model": Problem}})
def get_user(username: Annotated[str, Path(min_length=3)]) -> StoredUser:
    return find_user(username)


@app.get("/crash")
def crash() -> None:
    raise RuntimeError("database password is hunter2")  # pragma: allowlist secret


def main() -> None:
    USERS.clear()
    client = TestClient(app, raise_server_exceptions=False)  # show the 500 response, don't raise
    ok = {
        "username": "ada",
        "email": "ada@example.com",
        "password": "analytical1",  # pragma: allowlist secret
    }

    def show(label: str, response: Any) -> None:
        print(f"{label:30} -> {response.status_code} {response.headers['content-type']}")
        print(f"{'':33}{response.json()}")

    show("create ada", client.post("/users", json=ok))
    show("create ada again", client.post("/users", json=ok))
    bad = {"username": "Ada!", "email": "nope", "password": "short"}  # pragma: allowlist secret
    show("invalid fields", client.post("/users", json=bad))
    show("unknown field", client.post("/users", json={**ok, "username": "lin", "emial": "x"}))
    show("get ada", client.get("/users/ada"))
    show("get missing", client.get("/users/nobody"))
    logging.disable(logging.CRITICAL)  # keep the demo output tidy (the error IS logged normally)
    show("unexpected crash", client.get("/crash"))
    logging.disable(logging.NOTSET)
    USERS.clear()


def serve() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
