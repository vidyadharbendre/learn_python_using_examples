"""Structured logging set-up with structlog (module 11).

Call ``configure_logging`` once, at application start-up; get loggers with
``get_logger``. Every event gets a level, an ISO timestamp, any context bound with
``structlog.contextvars.bound_contextvars``, and secrets masked.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping
from typing import Any, TextIO

import structlog
from structlog.typing import EventDict, FilteringBoundLogger, Processor, WrappedLogger

SENSITIVE_KEYS = frozenset(
    {"password", "token", "secret", "authorization", "api_key", "card_number"}
)


def redact_secrets(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
    def clean(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                k: "***" if str(k).lower() in SENSITIVE_KEYS else clean(v) for k, v in value.items()
            }
        if isinstance(value, list | tuple):
            return [clean(v) for v in value]
        return value

    cleaned: EventDict = clean(event)
    return cleaned


def configure_logging(
    level: str = "INFO", *, json: bool = False, stream: TextIO | None = None
) -> None:
    """Global structlog configuration. In tests, call ``structlog.reset_defaults()`` after."""
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        redact_secrets,
        structlog.processors.JSONRenderer(sort_keys=True)
        if json
        else structlog.dev.ConsoleRenderer(colors=False),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[level.upper()]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stderr),
        cache_logger_on_first_use=False,  # so reconfiguring (e.g. in tests) takes effect
    )


def get_logger(**initial_values: Any) -> FilteringBoundLogger:
    logger: FilteringBoundLogger = structlog.get_logger(**initial_values)
    return logger
