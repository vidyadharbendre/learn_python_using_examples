"""
Lesson 6 — SOLID in Practice: a Checkout Service
================================================

Module 02_solid · Lesson 6 of 6 · Previous: dependency_inversion.py · Next module: 03_testing

All five principles working together in one small, realistic feature: checking out an
order (price it, charge the customer, save it, notify them).

The "before" version you would typically find in a codebase (sketch)::

    class CheckoutBad:
        def checkout(self, cart, customer_type, card_number, email):
            total = sum(...)                                  # pricing
            if customer_type == "vip": total *= 0.8           # OCP: if/elif grows
            elif customer_type == "premium": ...
            if not StripeApi().charge(card_number, total):    # DIP: hard-coded detail
                raise Exception("payment failed")             # vague error
            with open("orders.csv", "a") as f: ...            # SRP: persistence too
            smtplib.SMTP("smtp.x.com").sendmail(...)          # SRP + DIP again
            # untestable without Stripe, a disk, and an SMTP server

How each principle shows up below
---------------------------------
- **S**: ``PricingEngine`` prices, ``PaymentGateway`` charges, ``OrderRepository`` stores,
  ``Notifier`` notifies. ``CheckoutService`` only coordinates.
- **O**: new pricing rules are new ``PricingRule`` classes; nothing existing is edited.
- **L**: every rule, gateway, and repository honours its protocol's contract, so any of
  them can be substituted (including the in-memory fakes used in tests).
- **I**: ``CheckoutService`` depends on small protocols (``charge``; ``save``/``get``;
  ``send``), not on a giant "Backend" interface.
- **D**: ``CheckoutService`` receives abstractions in ``__init__``; concrete classes are
  chosen in ``build_demo_service`` (the composition root).

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5 of this module.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/solid_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k solid_in_practice

Try it yourself
---------------
1. Add a ``BuyXGetYFreeRule`` pricing rule. Which files/classes changed?
2. Add a ``FileOrderRepository`` that writes JSON (see 00_basics/files_and_paths.py).
3. Make the service refund the payment if saving the order fails. Write the test first.

Further reading
---------------
- Robert C. Martin, *Clean Architecture* (2017): chapters 7–11 cover SOLID
- Module 12_clean_architecture in this repo takes these ideas to whole applications.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# --- Domain ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CartItem:
    sku: str
    unit_price: float
    quantity: int = 1

    def __post_init__(self) -> None:
        if self.quantity < 1 or self.unit_price < 0:
            raise ValueError(f"invalid cart item: {self}")

    @property
    def subtotal(self) -> float:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Order:
    order_id: str
    customer_email: str
    items: tuple[CartItem, ...]
    total: float
    payment_ref: str


class CheckoutError(Exception):
    """Base class for checkout failures, so callers can catch them all."""


class EmptyCartError(CheckoutError):
    pass


class PaymentDeclinedError(CheckoutError):
    pass


# --- O: pricing rules (open for extension) --------------------------------------------


class PricingRule(Protocol):
    def apply(self, items: tuple[CartItem, ...], running_total: float) -> float:
        """Return the new running total. Must never return a negative number (LSP)."""
        ...


class PercentOffRule:
    def __init__(self, percent: float) -> None:
        self.percent = percent

    def apply(self, items: tuple[CartItem, ...], running_total: float) -> float:
        return running_total * (1 - self.percent / 100)


class BulkItemRule:
    """10% off any line with at least ``min_quantity`` units."""

    def __init__(self, min_quantity: int) -> None:
        self.min_quantity = min_quantity

    def apply(self, items: tuple[CartItem, ...], running_total: float) -> float:
        saving = sum(i.subtotal * 0.10 for i in items if i.quantity >= self.min_quantity)
        return max(0.0, running_total - saving)


class PricingEngine:
    """S: pricing only."""

    def __init__(self, rules: list[PricingRule] | None = None) -> None:
        self.rules = list(rules or [])

    def price(self, items: tuple[CartItem, ...]) -> float:
        total = sum(i.subtotal for i in items)
        for rule in self.rules:
            total = rule.apply(items, total)
        return round(total, 2)


# --- I + D: small abstractions the service depends on --------------------------------


class PaymentGateway(Protocol):
    def charge(self, amount: float, token: str) -> str:
        """Charge and return a payment reference, or raise PaymentDeclinedError."""
        ...


class OrderRepository(Protocol):
    def save(self, order: Order) -> None: ...

    def get(self, order_id: str) -> Order | None: ...


class Notifier(Protocol):
    def send(self, recipient: str, message: str) -> None: ...


# --- Concrete details (these would talk to Stripe, Postgres, SMTP in real life) --------


class FakePaymentGateway:
    """Declines the special token 'tok_declined'; approves everything else."""

    def __init__(self) -> None:
        self.charges: list[tuple[float, str]] = []

    def charge(self, amount: float, token: str) -> str:
        if token == "tok_declined":
            raise PaymentDeclinedError("card declined")
        self.charges.append((amount, token))
        return f"pay_{len(self.charges):04d}"


class InMemoryOrderRepository:
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}

    def save(self, order: Order) -> None:
        self._orders[order.order_id] = order

    def get(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)


@dataclass
class RecordingNotifier:
    sent: list[tuple[str, str]] = field(default_factory=list)

    def send(self, recipient: str, message: str) -> None:
        self.sent.append((recipient, message))


# --- The service: coordinates, owns no details -----------------------------------------


class CheckoutService:
    def __init__(
        self,
        pricing: PricingEngine,
        payments: PaymentGateway,
        orders: OrderRepository,
        notifier: Notifier,
    ) -> None:
        self.pricing = pricing
        self.payments = payments
        self.orders = orders
        self.notifier = notifier
        self._next_id = 1

    def checkout(self, items: list[CartItem], customer_email: str, payment_token: str) -> Order:
        if not items:
            raise EmptyCartError("cart is empty")
        frozen_items = tuple(items)
        total = self.pricing.price(frozen_items)
        payment_ref = self.payments.charge(total, payment_token)  # may raise; nothing saved

        order = Order(f"ORD-{self._next_id:04d}", customer_email, frozen_items, total, payment_ref)
        self._next_id += 1
        self.orders.save(order)
        self.notifier.send(customer_email, f"Thanks! Order {order.order_id} total {total:.2f}")
        return order


def build_demo_service(
    notifier: Notifier | None = None, orders: OrderRepository | None = None
) -> CheckoutService:
    """Composition root: the only function that knows the concrete classes."""
    return CheckoutService(
        pricing=PricingEngine([BulkItemRule(min_quantity=10), PercentOffRule(5)]),
        payments=FakePaymentGateway(),
        orders=orders or InMemoryOrderRepository(),
        notifier=notifier or RecordingNotifier(),
    )


def main() -> None:
    notifier = RecordingNotifier()
    orders = InMemoryOrderRepository()
    service = build_demo_service(notifier=notifier, orders=orders)
    cart = [CartItem("BOOK", 12.50, 2), CartItem("PEN", 1.00, 10)]

    order = service.checkout(cart, "ada@example.com", "tok_visa")
    print("order:", order.order_id, "| total:", order.total, "| payment:", order.payment_ref)
    print("saved:", orders.get(order.order_id) is not None)
    print("notified:", notifier.sent)

    for bad_cart, token in (([], "tok_visa"), (cart, "tok_declined")):
        try:
            service.checkout(bad_cart, "ada@example.com", token)
        except CheckoutError as err:
            print(f"{type(err).__name__}: {err}")


if __name__ == "__main__":
    main()
