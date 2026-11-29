"""
Lesson 3 — Behavioural Patterns II: Observer and an Event Bus
=============================================================

Module 05_design_patterns · Lesson 3 of 6 · Previous: strategy_and_command.py · Next: adapter_and_facade.py

When an order is placed, several things must happen: send a confirmation email, reserve
stock, update the sales dashboard. If ``place_order`` calls each of those directly, it
has to know about all of them, and every new reaction means editing it.

The **Observer** pattern flips this: the order service just announces "an order was
placed" (publishes an *event*), and any number of *subscribers* react. The publisher
doesn't know who is listening.

What you will learn
-------------------
- BEFORE: ``OrderServiceBad``, which calls email, inventory, and analytics itself.
- AFTER: events as small frozen dataclasses, and a typed ``EventBus`` with ``subscribe``
  and ``publish``.
- Returning an **unsubscribe** function from ``subscribe`` (no leaked listeners).
- Delivering an event to subscribers of its **base classes** too (``OrderEvent``).
- **Error isolation**: one failing subscriber must not stop the others.
- Where you already use observers: ``logging`` handlers, GUI callbacks, Django signals,
  webhooks, and message queues (the same idea across processes).

Key concepts
------------
observer · publish/subscribe · events · loose coupling · error isolation · unsubscribe

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 02_solid/dependency_inversion.py.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/observer_and_events.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k observer

Try it yourself
---------------
1. Add a ``FraudChecker`` subscriber that records orders over 1000. Which existing
   classes did you edit? (Only ``main``, where things are wired together.)
2. Add a ``once=True`` option to ``subscribe``: the handler runs for the first event only.
3. The bus is synchronous: a slow subscriber slows ``place_order`` down. How would a
   queue (or 06_asyncio_concurrency) change that, and what would you lose?

Further reading
---------------
- Observer:            https://refactoring.guru/design-patterns/observer
- Publish/subscribe:   https://en.wikipedia.org/wiki/Publish%E2%80%93subscribe_pattern
- Martin Fowler, "What do you mean by Event-Driven?":
  https://martinfowler.com/articles/201701-event-driven.html
- logging handlers (observers in the stdlib): https://docs.python.org/3/howto/logging.html
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, TypeVar

# ======================================================================================
# BEFORE: the service knows about (and is coupled to) every reaction
# ======================================================================================


class OrderServiceBad:
    def __init__(self) -> None:
        self.emails_sent: list[str] = []
        self.reserved: list[str] = []
        self.revenue = Decimal("0")

    def place_order(self, order_id: str, email: str, total: Decimal) -> None:
        # ...save the order, then:
        self.emails_sent.append(email)  # email logic in the order service?
        self.reserved.append(order_id)  # inventory logic too?
        self.revenue += total  # and analytics. Each new reaction = edit this method.


# ======================================================================================
# AFTER: events + an event bus
# ======================================================================================


@dataclass(frozen=True)
class OrderEvent:
    """Base class: subscribe to this to hear about every order event."""

    order_id: str


@dataclass(frozen=True)
class OrderPlaced(OrderEvent):
    email: str
    total: Decimal


@dataclass(frozen=True)
class OrderCancelled(OrderEvent):
    reason: str


EventT = TypeVar("EventT")


@dataclass(frozen=True)
class HandlerError:
    handler: str
    event: object
    error: Exception


class EventBus:
    def __init__(self) -> None:
        self._handlers: defaultdict[type[Any], list[Callable[[Any], None]]] = defaultdict(list)

    def subscribe(
        self, event_type: type[EventT], handler: Callable[[EventT], None]
    ) -> Callable[[], None]:
        """Register ``handler`` for ``event_type`` (and its subclasses). Returns unsubscribe."""
        self._handlers[event_type].append(handler)

        def unsubscribe() -> None:
            if handler in self._handlers[event_type]:
                self._handlers[event_type].remove(handler)

        return unsubscribe

    def publish(self, event: object) -> list[HandlerError]:
        """Call every matching handler. Errors are collected, not raised, so one broken
        subscriber can't stop the others. The caller decides what to do with them."""
        errors: list[HandlerError] = []
        # type(event).__mro__ is the class and all its bases: OrderPlaced, OrderEvent, object
        for cls in type(event).__mro__:
            for handler in list(self._handlers.get(cls, [])):  # copy: handlers may unsubscribe
                try:
                    handler(event)
                except Exception as err:  # broad on purpose: isolating subscribers is the point
                    name = getattr(handler, "__qualname__", repr(handler))
                    errors.append(HandlerError(name, event, err))
        return errors

    def subscriber_count(self, event_type: type[Any]) -> int:
        return len(self._handlers.get(event_type, []))


# --- subscribers: each one knows about events, none knows about the others -----------


@dataclass
class EmailNotifier:
    sent: list[str] = field(default_factory=list)

    def on_order_placed(self, event: OrderPlaced) -> None:
        self.sent.append(f"to {event.email}: order {event.order_id} confirmed ({event.total})")


@dataclass
class Inventory:
    reserved: set[str] = field(default_factory=set)

    def on_order_placed(self, event: OrderPlaced) -> None:
        self.reserved.add(event.order_id)

    def on_order_cancelled(self, event: OrderCancelled) -> None:
        self.reserved.discard(event.order_id)


@dataclass
class SalesDashboard:
    revenue: Decimal = Decimal("0")

    def on_order_placed(self, event: OrderPlaced) -> None:
        self.revenue += event.total


@dataclass
class AuditLog:
    lines: list[str] = field(default_factory=list)

    def on_any_order_event(self, event: OrderEvent) -> None:
        self.lines.append(f"{type(event).__name__}({event.order_id})")


class OrderService:
    """Depends only on the bus. It publishes facts and moves on."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus

    def place_order(self, order_id: str, email: str, total: Decimal) -> list[HandlerError]:
        # ...save the order, then announce it:
        return self._bus.publish(OrderPlaced(order_id, email, total))

    def cancel_order(self, order_id: str, reason: str) -> list[HandlerError]:
        return self._bus.publish(OrderCancelled(order_id, reason))


def main() -> None:
    bus = EventBus()
    email, inventory, dashboard, audit = EmailNotifier(), Inventory(), SalesDashboard(), AuditLog()

    # Wiring happens in ONE place (the "composition root"), not inside the service.
    bus.subscribe(OrderPlaced, email.on_order_placed)
    bus.subscribe(OrderPlaced, inventory.on_order_placed)
    bus.subscribe(OrderPlaced, dashboard.on_order_placed)
    bus.subscribe(OrderCancelled, inventory.on_order_cancelled)
    bus.subscribe(OrderEvent, audit.on_any_order_event)  # base class: hears everything

    def flaky_subscriber(event: OrderPlaced) -> None:
        raise ConnectionError("analytics service is down")

    stop_flaky = bus.subscribe(OrderPlaced, flaky_subscriber)

    service = OrderService(bus)
    errors = service.place_order("A-1", "ada@example.com", Decimal("40.00"))
    print("errors (others still ran):", [f"{e.handler}: {e.error}" for e in errors])
    stop_flaky()  # unsubscribe
    service.place_order("A-2", "lin@example.com", Decimal("15.50"))
    service.cancel_order("A-1", "changed mind")

    print("emails:   ", email.sent)
    print("reserved: ", sorted(inventory.reserved))
    print("revenue:  ", dashboard.revenue)
    print("audit:    ", audit.lines)


if __name__ == "__main__":
    main()
