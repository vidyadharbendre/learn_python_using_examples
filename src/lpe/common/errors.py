"""Application error hierarchy.

One base class, ``AppError``, with a stable machine-readable ``code``, an HTTP status
for web adapters, and a ``retryable`` flag that ``lpe.common.retry`` respects. Raise the
subclass that describes *what went wrong*; adapters decide how to show it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar


class AppError(Exception):
    code: ClassVar[str] = "app_error"
    http_status: ClassVar[int] = 500
    retryable: ClassVar[bool] = False

    def __init__(self, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        """A JSON-friendly shape for logs and API responses."""
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return body

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.message!r})"


class ValidationFailed(AppError):
    code = "validation_failed"
    http_status = 422


class NotFound(AppError):
    code = "not_found"
    http_status = 404


class Conflict(AppError):
    code = "conflict"
    http_status = 409


class ConfigurationError(AppError):
    """The application can't start: missing or invalid configuration."""

    code = "configuration_error"


class ExternalServiceError(AppError):
    """A dependency failed. Retryable by default: the next attempt may succeed."""

    code = "external_service_error"
    http_status = 502
    retryable = True


class Timeout(ExternalServiceError):
    code = "timeout"
    http_status = 504
