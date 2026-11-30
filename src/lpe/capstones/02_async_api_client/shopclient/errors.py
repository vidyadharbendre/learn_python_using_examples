"""Milestone 1: the SDK's errors. Callers catch these, never httpx exceptions.

All of them are ``lpe.common.errors.AppError`` subclasses, so the shared retry policy
already knows which ones are worth retrying (``retryable``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from lpe.common.errors import AppError


class ShopError(AppError):
    code = "shop_error"


class Unauthorized(ShopError):
    code = "unauthorized"
    http_status = 401


class NotFound(ShopError):
    code = "not_found"
    http_status = 404


class InvalidRequest(ShopError):
    """The API rejected our input (422). ``errors`` lists the fields."""

    code = "invalid_request"
    http_status = 422

    def __init__(
        self,
        message: str,
        *,
        errors: list[dict[str, Any]] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message, details=details)
        self.errors = errors or []


class RateLimited(ShopError):
    code = "rate_limited"
    http_status = 429
    retryable = True

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(
            message, details={"retry_after": retry_after} if retry_after is not None else None
        )
        self.retry_after = retry_after


class ServerError(ShopError):
    code = "server_error"
    http_status = 502
    retryable = True


class TransportError(ShopError):
    """No usable answer: a timeout, a refused connection, a dropped connection."""

    code = "transport_error"
    http_status = 503
    retryable = True


class InvalidResponse(ShopError):
    """The API answered, but not with the shape we expected. Retrying won't fix it."""

    code = "invalid_response"
    http_status = 502


class CircuitOpen(ShopError):
    """Too many recent failures: calls fail fast without touching the network."""

    code = "circuit_open"
    http_status = 503

    def __init__(self, retry_in: float) -> None:
        super().__init__(f"circuit open; retry in {retry_in:.1f}s", details={"retry_in": retry_in})
        self.retry_in = retry_in
