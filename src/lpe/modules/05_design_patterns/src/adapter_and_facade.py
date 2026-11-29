"""
Lesson 4 — Structural Patterns I: Adapter and Facade
====================================================

Module 05_design_patterns · Lesson 4 of 6 · Previous: observer_and_events.py · Next: decorators_and_proxies.py

Structural patterns are about **how objects fit together**. Two of the most useful:

- **Adapter**: you have code that expects one interface (our ``PaymentGateway``) and a
  class with a different one (a vendor SDK you can't edit). An adapter wraps the vendor
  class and translates: units (Decimal -> cents), names, return shapes, and exceptions.
- **Facade**: a checkout touches inventory, payments, shipping, and notifications, each
  with its own API. A facade offers **one simple method** (``place_order``) and handles
  the order of calls, including undoing earlier steps when a later one fails.

What you will learn
-------------------
- Defining the interface **your** code wants first (a Protocol), then adapting to it.
- Translating a vendor's dict responses and exceptions into your own types, so vendor
  details never leak into business code (an "anti-corruption layer").
- Swapping vendors (``AcmePayAdapter`` vs ``FakeGateway``) without touching the checkout.
- A facade that coordinates subsystems and **compensates** (releases stock) on failure.
- The difference: an adapter *changes* an interface; a facade *simplifies* several.

Key concepts
------------
adapter · wrapper · anti-corruption layer · facade · subsystem · compensation

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 02_solid/dependency_inversion.py (Protocols, fakes).
- Nothing to install: the "vendor SDK" below is a fictional stand-in.

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/adapter_and_facade.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k adapter_and_facade

Try it yourself
---------------
1. A second vendor, ``ZetaPay``, takes ``pay(amount_str="12.50", ccy="USD", source=token)``
   and returns ``(bool, str)``. Write ``ZetaPayAdapter``. What did you change in checkout?
2. Make ``CheckoutFacade`` also refund the payment if creating the shipping label fails.
3. Where does a facade stop being helpful and become a "god object"? (See 02_solid/SRP.)

Further reading
---------------
- Adapter:  https://refactoring.guru/design-patterns/adapter
- Facade:   https://refactoring.guru/design-patterns/facade
- Anti-corruption layer:
  https://learn.microsoft.com/azure/architecture/patterns/anti-corruption-layer
- Compensating transactions:
  https://learn.microsoft.com/azure/architecture/patterns/compensating-transaction
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

# ======================================================================================
# The vendor SDK: pretend this is a third-party package. We can't (and shouldn't) edit it.
# ======================================================================================


class AcmePayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class AcmePayClient:
    """Integer cents, its own currency codes, dict responses, and its own exceptions."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._next_txn = 1000

    def make_payment(self, cents: int, curr_code: str, card: str) -> dict[str, Any]:
        self.calls.append({"cents": cents, "curr_code": curr_code, "card": card})
        if card == "tok_network_down":
            raise AcmePayError("E_NET", "upstream network unavailable")
        if card == "tok_declined":
            return {"status": "DECLINED", "decline_reason": "insufficient_funds"}
        self._next_txn += 1
        return {"status": "OK", "txn": f"acme_{self._next_txn}"}


# ======================================================================================
# The interface OUR code wants, in OUR terms
# ======================================================================================


@dataclass(frozen=True)
class PaymentResult:
    ok: bool
    reference: str = ""
    error: str = ""


class PaymentGateway(Protocol):
    def charge(self, amount: Decimal, currency: str, token: str) -> PaymentResult: ...


# ======================================================================================
# ADAPTER: AcmePayClient -> PaymentGateway
# ======================================================================================


class AcmePayAdapter:
    """Wraps (composition, not inheritance) the vendor client and translates everything."""

    CURRENCY_CODES = {"USD": "US", "EUR": "EU", "GBP": "GB", "INR": "IN"}

    def __init__(self, client: AcmePayClient) -> None:
        self._client = client

    def charge(self, amount: Decimal, currency: str, token: str) -> PaymentResult:
        if currency not in self.CURRENCY_CODES:
            return PaymentResult(ok=False, error=f"unsupported currency {currency}")
        cents = int((amount * 100).to_integral_value())  # Decimal("12.50") -> 1250
        try:
            response = self._client.make_payment(cents, self.CURRENCY_CODES[currency], token)
        except AcmePayError as err:  # vendor exception -> our result type
            return PaymentResult(ok=False, error=f"gateway error {err.code}: {err}")
        if response.get("status") == "OK":
            return PaymentResult(ok=True, reference=str(response["txn"]))
        return PaymentResult(ok=False, error=str(response.get("decline_reason", "declined")))


@dataclass
class FakeGateway:
    """A second implementation of the same interface: for tests and local development."""

    approve: bool = True
    charges: list[tuple[Decimal, str]] = field(default_factory=list)

    def charge(self, amount: Decimal, currency: str, token: str) -> PaymentResult:
        self.charges.append((amount, currency))
        if self.approve:
            return PaymentResult(ok=True, reference=f"fake_{len(self.charges)}")
        return PaymentResult(ok=False, error="declined by fake")


# ======================================================================================
# FACADE: one simple entry point over several subsystems
# ======================================================================================


class OutOfStock(Exception):
    pass


@dataclass
class InventoryService:
    stock: dict[str, int]
    reserved: dict[str, int] = field(default_factory=dict)

    def reserve(self, sku: str, quantity: int) -> None:
        if self.stock.get(sku, 0) < quantity:
            raise OutOfStock(f"only {self.stock.get(sku, 0)} x {sku} left")
        self.stock[sku] -= quantity
        self.reserved[sku] = self.reserved.get(sku, 0) + quantity

    def release(self, sku: str, quantity: int) -> None:
        self.stock[sku] += quantity
        self.reserved[sku] -= quantity


@dataclass
class ShippingService:
    labels: list[str] = field(default_factory=list)

    def create_label(self, order_id: str, address: str) -> str:
        label = f"LBL-{order_id}"
        self.labels.append(f"{label} -> {address}")
        return label


@dataclass
class NotificationService:
    outbox: list[str] = field(default_factory=list)

    def send(self, to: str, message: str) -> None:
        self.outbox.append(f"{to}: {message}")


@dataclass(frozen=True)
class CartLine:
    sku: str
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True)
class Receipt:
    order_id: str
    ok: bool
    total: Decimal
    payment_reference: str = ""
    label: str = ""
    error: str = ""


class CheckoutFacade:
    """Callers see one method. The facade owns the order of steps and the rollback."""

    def __init__(
        self,
        inventory: InventoryService,
        payments: PaymentGateway,
        shipping: ShippingService,
        notifications: NotificationService,
    ) -> None:
        self._inventory = inventory
        self._payments = payments
        self._shipping = shipping
        self._notifications = notifications

    def place_order(
        self, order_id: str, lines: list[CartLine], token: str, email: str, address: str
    ) -> Receipt:
        total = sum((line.unit_price * line.quantity for line in lines), Decimal("0"))
        reserved: list[CartLine] = []
        try:
            for line in lines:
                self._inventory.reserve(line.sku, line.quantity)
                reserved.append(line)
        except OutOfStock as err:
            self._release(reserved)
            return Receipt(order_id, ok=False, total=total, error=str(err))

        payment = self._payments.charge(total, "USD", token)
        if not payment.ok:
            self._release(reserved)  # compensate: undo the step that already succeeded
            return Receipt(order_id, ok=False, total=total, error=f"payment: {payment.error}")

        label = self._shipping.create_label(order_id, address)
        self._notifications.send(email, f"Order {order_id} confirmed, total {total}")
        return Receipt(order_id, True, total, payment_reference=payment.reference, label=label)

    def _release(self, lines: list[CartLine]) -> None:
        for line in lines:
            self._inventory.release(line.sku, line.quantity)


def main() -> None:
    print("— Adapter —")
    adapter = AcmePayAdapter(AcmePayClient())
    for token in ("tok_visa", "tok_declined", "tok_network_down"):
        print(f"{token:18} -> {adapter.charge(Decimal('12.50'), 'USD', token)}")
    print("unsupported      ->", adapter.charge(Decimal("1"), "JPY", "tok_visa"))

    print("\n— Facade —")
    inventory = InventoryService(stock={"MUG": 5, "TEE": 1})
    checkout = CheckoutFacade(inventory, adapter, ShippingService(), NotificationService())
    cart = [CartLine("MUG", 2, Decimal("8.00")), CartLine("TEE", 1, Decimal("20.00"))]
    print(checkout.place_order("O-1", cart, "tok_visa", "ada@example.com", "1 Main St"))
    print("stock after O-1:", inventory.stock)
    print(checkout.place_order("O-2", cart, "tok_visa", "lin@example.com", "2 Side St"))
    declined = checkout.place_order(
        "O-3", [CartLine("MUG", 1, Decimal("8.00"))], "tok_declined", "x@example.com", "3 Rd"
    )
    print(declined)
    print("stock after failures (rolled back):", inventory.stock)


if __name__ == "__main__":
    main()
