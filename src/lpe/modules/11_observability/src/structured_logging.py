"""
Lesson 2 — Structured Logging with structlog: Events, Context, and Safe Output
===============================================================================

Module 11_observability · Lesson 2 of 6 · Previous: logging_fundamentals.py · Next: metrics_and_instrumentation.py

A log line like ``"payment captured for order A-1 (850 cents) by user 42"`` is easy for
a person to read and hard for a machine to search: to find every payment over 10 EUR
you'd need a regular expression and luck. **Structured logs** are key-value events::

    {"event": "payment_captured", "order_id": "A-1", "amount_cents": 850, "user_id": 42,
     "request_id": "r-7f3a", "level": "info", "timestamp": "2026-11-30T09:15:00Z"}

Log platforms (Loki, Elasticsearch, Datadog, CloudWatch) can then filter and aggregate
them directly: ``amount_cents > 1000 AND level = "error"``.

What you will learn
-------------------
- ``structlog``: log an **event name** plus keyword arguments, not a sentence.
- **Processors**: a pipeline of small functions that each add or change a key (level,
  timestamp, context), ending in a **renderer** (JSON for machines, console for humans).
- **Binding**: ``log.bind(order_id=...)`` returns a logger that adds the key to every
  later event, so you can't forget it.
- **Context variables**: ``bound_contextvars(request_id=...)`` attaches a request ID to
  every log line in a request, including lines from functions that never received it.
  (Same ``ContextVar`` idea as 08 lesson 4; it works across ``await`` too.)
- A **redaction** processor: passwords, tokens, and card numbers never reach the logs.
- Level filtering and an injectable clock, so output is testable and deterministic.

Key concepts
------------
structured logging · event · key-value pairs · processor pipeline · renderer · JSON lines ·
bound logger · context variables · correlation ID · redaction · log levels

Prerequisites
-------------
- Python 3.11 or newer. Lesson 1. 08_fastapi_service/routers_and_structure.py (ContextVar).
- structlog (a project dependency): ``python -c "import structlog; print(structlog.__version__)"``.

How to run
----------
::

    python src/lpe/modules/11_observability/src/structured_logging.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k structured_logging

Try it yourself
---------------
1. Add a processor that adds ``service="shop"`` and ``version="1.4.2"`` to every event.
   Why is that useful when ten services send logs to the same place?
2. Extend ``redact`` to mask anything that *looks* like a card number (13–19 digits) in
   any string value, not just under known key names.
3. Log the same 1,000 events with the JSON and the console renderers and compare sizes.
   Which would you choose for production, and which for your terminal?

Further reading
---------------
- structlog documentation:  https://www.structlog.org/en/stable/
- structlog, context variables: https://www.structlog.org/en/stable/contextvars.html
- structlog with the standard library (``ProcessorFormatter``):
  https://www.structlog.org/en/stable/standard-library.html
- OWASP Logging Cheat Sheet (what never to log):
  https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal, TextIO

import structlog
from structlog.contextvars import bound_contextvars, merge_contextvars
from structlog.typing import EventDict, FilteringBoundLogger, Processor, WrappedLogger

Clock = Callable[[], float]

# ======================================================================================
# Processors: each takes (logger, method_name, event_dict) and returns the event_dict
# ======================================================================================

SENSITIVE_KEYS = frozenset({"password", "token", "authorization", "card_number", "cvv", "secret"})


def redact(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
    """Mask sensitive values, at any nesting depth, before anything is written."""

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


def timestamper(clock: Clock) -> Processor:
    """Like ``structlog.processors.TimeStamper``, but with an injectable clock for tests."""

    def add_timestamp(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
        event["timestamp"] = (
            datetime.fromtimestamp(clock(), UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        return event

    return add_timestamp


def make_logger(
    stream: TextIO,
    renderer: Literal["json", "console"] = "json",
    level: int = logging.INFO,
    clock: Clock = time.time,
) -> FilteringBoundLogger:
    """Build an isolated logger. (Apps usually call ``structlog.configure`` once instead;
    building loggers explicitly keeps the demo and the tests independent of each other.)"""
    processors: list[Processor] = [
        merge_contextvars,  # adds request_id etc. from bound_contextvars()
        structlog.processors.add_log_level,
        timestamper(clock),
        structlog.processors.format_exc_info,  # turns exc_info=True into a "exception" string
        redact,  # LAST before rendering, so nothing added earlier can leak
        structlog.processors.JSONRenderer(sort_keys=True)
        if renderer == "json"
        else structlog.dev.ConsoleRenderer(colors=False),
    ]
    logger: FilteringBoundLogger = structlog.wrap_logger(
        structlog.PrintLogger(file=stream),
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(level),  # drops events below `level`
    )
    return logger


def parse_json_lines(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


# ======================================================================================
# Application code that logs events
# ======================================================================================


def charge(
    log: FilteringBoundLogger, order_id: str, amount_cents: int, card: dict[str, str]
) -> bool:
    log = log.bind(order_id=order_id)  # every event below carries order_id automatically
    log.debug("charge_started", amount_cents=amount_cents)
    if card.get("status") == "expired":
        log.warning(
            "payment_declined", reason="card_expired", card=card
        )  # card number gets redacted
        return False
    log.info("payment_captured", amount_cents=amount_cents)
    return True


def reserve_stock(log: FilteringBoundLogger, sku: str) -> None:
    """Never receives the request ID, yet its events carry it (context variables)."""
    log.info("stock_reserved", sku=sku)


def handle_request(
    log: FilteringBoundLogger, request_id: str, user_id: int, order_id: str, card: dict[str, str]
) -> None:
    with bound_contextvars(request_id=request_id, user_id=user_id):  # for everything inside
        log.info("request_started", path="/checkout")
        reserve_stock(log, "MUG-1")
        ok = charge(log, order_id, 850, card)
        log.info("request_finished", status=200 if ok else 402)


async def handle_concurrently(log: FilteringBoundLogger) -> None:
    """Context variables are per-task: concurrent requests never mix up their IDs."""

    async def one(request_id: str) -> None:
        with bound_contextvars(request_id=request_id):
            await asyncio.sleep(0)  # let the other task run in between
            log.info("step", n=1)
            await asyncio.sleep(0)
            log.info("step", n=2)

    async with asyncio.TaskGroup() as tg:
        tg.create_task(one("req-A"))
        tg.create_task(one("req-B"))


def main() -> None:
    def frozen() -> float:  # a fixed clock: the same output every run
        return 1_796_000_000.0

    card_ok = {"card_number": "4111111111111111", "status": "ok"}
    card_expired = {"card_number": "4000000000000069", "status": "expired"}

    print("— JSON lines (for machines) —")
    stream = io.StringIO()
    log = make_logger(stream, "json", clock=frozen)
    handle_request(log, "req-7f3a", 42, "A-1", card_ok)
    handle_request(log, "req-9b21", 7, "A-2", card_expired)
    for line in stream.getvalue().splitlines():
        print("  ", line)

    events = parse_json_lines(stream.getvalue())
    declined = [e for e in events if e["event"] == "payment_declined"]
    print(
        f"\n  query: payment_declined -> {[(e['request_id'], e['order_id'], e['reason']) for e in declined]}"
    )
    print("  card number in the output?", "4000000000000069" in stream.getvalue())

    print("\n— console (for humans), DEBUG level —")
    stream = io.StringIO()
    handle_request(
        make_logger(stream, "console", level=logging.DEBUG, clock=frozen),
        "req-1",
        1,
        "A-3",
        card_ok,
    )
    for line in stream.getvalue().splitlines():
        print("  ", line)

    print("\n— concurrent requests keep their own context —")
    stream = io.StringIO()
    asyncio.run(handle_concurrently(make_logger(stream, clock=frozen)))
    print("  ", [(e["request_id"], e["n"]) for e in parse_json_lines(stream.getvalue())])

    print("\n— exceptions —")
    stream = io.StringIO()
    log = make_logger(stream, clock=frozen)
    try:
        prices: dict[str, int] = {}
        print(prices["missing"])  # raises KeyError
    except KeyError:
        log.error("lookup_failed", exc_info=True)
    event = parse_json_lines(stream.getvalue())[0]
    print(
        f"   event={event['event']} level={event['level']} exception starts: {event['exception'].splitlines()[0]!r}"
    )


if __name__ == "__main__":
    main()
