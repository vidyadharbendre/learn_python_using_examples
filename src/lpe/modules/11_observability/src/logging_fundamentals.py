"""
Lesson 1 — Logging Fundamentals: Loggers, Levels, Handlers, and Configuration
==============================================================================

Module 11_observability · Lesson 1 of 6 · Previous module: 10_storage_caching · Next: structured_logging.py

**Observability** is being able to answer "what is my system doing, and why?" from the
outside, without adding new code or attaching a debugger. It rests on three signals:

- **Logs**: what happened ("payment declined for order A-1").
- **Metrics**: how much and how fast ("2% of payments failed in the last 5 minutes").
- **Traces**: where the time went in one request ("380 ms, 300 of them waiting for the bank").

This module covers all three, then health checks and SLOs, then puts them together.
It starts with Python's standard ``logging`` module, which every library you use already
speaks, so understanding it is not optional.

What you will learn
-------------------
- ``logging.getLogger(__name__)``: one logger per module, arranged in a **hierarchy** by
  dotted name (``shop.payments`` is a child of ``shop``).
- **Levels** (DEBUG < INFO < WARNING < ERROR < CRITICAL): what each is for, and how the
  logger's level and the handler's level both filter.
- **Handlers** decide *where* records go (console, file); **formatters** decide *how* they look.
- **Propagation**: records travel up to parent loggers' handlers (and how that causes
  duplicate lines).
- ``logger.exception(...)`` inside ``except`` to include the traceback.
- Lazy formatting: ``logger.info("user %s", user_id)``, not an f-string.
- **Libraries vs applications**: libraries only *emit* (and add a ``NullHandler``);
  applications *configure*, once, at startup, with ``logging.config.dictConfig``.
- Testing logs with pytest's ``caplog`` fixture.

Key concepts
------------
observability · logs / metrics / traces · logger hierarchy · log levels · handler ·
formatter · propagation · dictConfig · NullHandler · caplog

Prerequisites
-------------
- Python 3.11 or newer. Modules 00–10 (logging appeared in 07 and 08).
- Nothing to install: ``logging`` is in the standard library.

How to run
----------
::

    python src/lpe/modules/11_observability/src/logging_fundamentals.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k logging_fundamentals

Try it yourself
---------------
1. Set the ``shop.payments`` logger to DEBUG in ``LOGGING_CONFIG`` while keeping
   everything else at INFO. Which lines appear now?
2. Add a second handler that writes WARNING and above to ``errors.log``. Why give the
   *handler* a level instead of the logger?
3. Remove ``"propagate": False`` from the ``shop`` logger and attach a handler to the
   root logger too. Why does every line now appear twice?

Further reading
---------------
- Logging HOWTO:            https://docs.python.org/3/howto/logging.html
- Logging cookbook:         https://docs.python.org/3/howto/logging-cookbook.html
- logging.config.dictConfig: https://docs.python.org/3/library/logging.config.html#logging-config-dictschema
- "Configuring logging for a library":
  https://docs.python.org/3/howto/logging.html#configuring-logging-for-a-library
- pytest caplog:            https://docs.pytest.org/en/stable/how-to/logging.html
"""

from __future__ import annotations

import io
import logging
import logging.config
from typing import Any

# ======================================================================================
# Library-style code: get a logger, emit records, never configure anything
# ======================================================================================

payments_log = logging.getLogger("shop.payments")  # in real code: logging.getLogger(__name__)
inventory_log = logging.getLogger("shop.inventory")
# A library's only setup: "don't warn if nobody configured logging". When the application
# later runs dictConfig, it resets this child logger's handlers, which is exactly right.
payments_log.addHandler(logging.NullHandler())


class PaymentDeclined(Exception):
    pass


def charge(order_id: str, amount_cents: int, card: str) -> str:
    payments_log.debug(
        "charging order=%s amount_cents=%d", order_id, amount_cents
    )  # detail for debugging
    if card == "expired":
        payments_log.warning("card expired for order=%s", order_id)  # unusual, but handled
        raise PaymentDeclined("card expired")
    if card == "bank-down":
        try:
            raise ConnectionError("bank API timed out")
        except ConnectionError:
            payments_log.exception("bank unavailable for order=%s", order_id)  # ERROR + traceback
            raise
    payments_log.info(
        "payment captured order=%s amount_cents=%d", order_id, amount_cents
    )  # a business event
    return f"pay_{order_id}"


def reserve(sku: str, quantity: int) -> None:
    inventory_log.info("reserved sku=%s quantity=%d", sku, quantity)


# ======================================================================================
# Application-style configuration: once, at startup, in one place
# ======================================================================================

LOGGING_CONFIG: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,  # keep loggers that libraries already created
    "formatters": {
        "plain": {
            "format": "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
            "datefmt": "%H:%M:%S",
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain", "level": "DEBUG"},
    },
    "loggers": {
        "shop": {"handlers": ["console"], "level": "INFO", "propagate": False},  # applies to shop.*
    },
    "root": {"level": "WARNING"},  # everything else: warnings and above only
}


def configure(stream: io.TextIOBase | None = None, level: str = "INFO") -> None:
    """Apply LOGGING_CONFIG, optionally sending output to ``stream`` (for the demo)."""
    config = {
        **LOGGING_CONFIG,
        "handlers": {"console": {**LOGGING_CONFIG["handlers"]["console"]}},
        "loggers": {"shop": {**LOGGING_CONFIG["loggers"]["shop"], "level": level}},
    }
    if stream is not None:
        config["handlers"]["console"]["stream"] = stream
    logging.config.dictConfig(config)


def reset_logging() -> None:
    """Undo ``configure``: an empty dictConfig would leave the ``shop`` logger's handler
    and ``propagate=False`` in place, hiding its records from pytest's caplog."""
    shop = logging.getLogger("shop")
    for handler in list(shop.handlers):
        shop.removeHandler(handler)
    shop.setLevel(logging.NOTSET)
    shop.propagate = True


def checkout(order_id: str, card: str) -> str | None:
    reserve("MUG-1", 1)
    try:
        return charge(order_id, 850, card)
    except (PaymentDeclined, ConnectionError):
        return None  # already logged where it happened; don't log the same error twice


def main() -> None:
    for level in ("INFO", "DEBUG"):
        stream = io.StringIO()
        configure(stream, level=level)
        for order_id, card in (("A-1", "ok"), ("A-2", "expired"), ("A-3", "bank-down")):
            checkout(order_id, card)
        lines = stream.getvalue().splitlines()
        print(f"— shop loggers at {level}: {len(lines)} lines —")
        for line in lines:
            if not line.startswith(("Traceback", "  ", "ConnectionError")):
                print("  ", line[9:])  # drop the time, so the output is the same every run
        tracebacks = sum(line.startswith("Traceback") for line in lines)
        print(f"   ({tracebacks} traceback included by logger.exception)")

    print("\n— the hierarchy —")
    print("  parent of shop.payments:", payments_log.parent.name if payments_log.parent else None)
    print(
        "  effective level of shop.payments:",
        logging.getLevelName(payments_log.getEffectiveLevel()),
    )
    reset_logging()  # leave logging as we found it, for whoever runs next


if __name__ == "__main__":
    main()
