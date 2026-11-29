"""
Lesson 5 — D: Dependency Inversion Principle (DIP)
==================================================

Module 02_solid · Lesson 5 of 6 · Previous: interface_segregation.py · Next: solid_in_practice.py

The principle
-------------
    "High-level modules should not depend on low-level modules. Both should depend on
    abstractions."  — Robert C. Martin

Business logic ("notify the customer when an order ships") is the valuable, stable part.
Details (SMTP, SMS gateways, databases) change often. If the business class creates its
own ``SmtpClient()``, it is welded to that detail and can't be tested without a real
server. Instead, the business code declares the **abstraction it needs** (a Protocol), and
the concrete detail is **passed in** (dependency injection).

What you will learn
-------------------
- The smell: ``self.client = SmtpClient()`` inside a business class.
- Defining the abstraction from the *caller's* point of view (``MessageSender``).
- Constructor injection: ``OrderNotifier(sender)``.
- Test doubles: an ``InMemorySender`` that records messages; no network needed.
- The **composition root**: one place (``build_notifier``) that picks the real classes.
- DIP (a design principle) vs DI (the technique of passing dependencies in).

Key concepts
------------
abstractions · dependency injection · composition root · test doubles · decoupling

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4 and 01_oop_foundations/composition.py.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/02_solid/src/dependency_inversion.py

How to test
-----------
::

    python -m pytest tests/modules/test_02_solid.py -k dependency_inversion

Try it yourself
---------------
1. Add a ``SlackSender`` and a ``"slack"`` option in ``build_notifier``. Did ``OrderNotifier``
   change?
2. Add a ``FailingSender`` test double that raises, and make ``OrderNotifier`` return
   ``False`` instead of crashing.
3. Try to write a unit test for ``OrderNotifierBad`` that doesn't "connect" to SMTP.

Further reading
---------------
- Dependency inversion principle: https://en.wikipedia.org/wiki/Dependency_inversion_principle
- Dependency injection:           https://en.wikipedia.org/wiki/Dependency_injection
- Martin Fowler, "Inversion of Control Containers and the Dependency Injection pattern":
  https://martinfowler.com/articles/injection.html
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# ======================================================================================
# BEFORE: business logic welded to a concrete detail
# ======================================================================================


class SmtpClient:
    """Pretend low-level detail. Real code would open a network connection here."""

    def __init__(self, host: str = "smtp.example.com") -> None:
        self.host = host
        self.outbox: list[str] = []

    def send_mail(self, to: str, subject: str, body: str) -> None:
        self.outbox.append(f"[{self.host}] {to} | {subject} | {body}")


class OrderNotifierBad:
    def __init__(self) -> None:
        self.client = SmtpClient()  # hard-coded: can't swap, can't fake, can't configure

    def order_shipped(self, email: str, order_id: str) -> None:
        self.client.send_mail(email, "Shipped", f"Order {order_id} is on its way")


# ======================================================================================
# AFTER: both sides depend on an abstraction
# ======================================================================================


class MessageSender(Protocol):
    """The abstraction, owned by the business side and shaped by what IT needs."""

    def send(self, recipient: str, message: str) -> None: ...


class EmailSender:
    """Low-level detail #1, adapting SMTP to the abstraction."""

    def __init__(self, client: SmtpClient) -> None:
        self.client = client

    def send(self, recipient: str, message: str) -> None:
        self.client.send_mail(recipient, "Order update", message)


class SmsSender:
    """Low-level detail #2."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, recipient: str, message: str) -> None:
        self.sent.append(f"SMS {recipient}: {message[:160]}")


@dataclass
class InMemorySender:
    """Test double: records messages instead of sending them."""

    messages: list[tuple[str, str]] = field(default_factory=list)

    def send(self, recipient: str, message: str) -> None:
        self.messages.append((recipient, message))


class OrderNotifier:
    """High-level policy. Knows WHAT to say and WHEN, not HOW it is delivered."""

    def __init__(self, sender: MessageSender) -> None:
        self.sender = sender

    def order_shipped(self, recipient: str, order_id: str) -> None:
        self.sender.send(recipient, f"Order {order_id} is on its way")

    def order_delivered(self, recipient: str, order_id: str) -> None:
        self.sender.send(recipient, f"Order {order_id} was delivered")


def build_notifier(channel: str) -> OrderNotifier:
    """Composition root: the ONE place that chooses concrete classes (often from config)."""
    senders: dict[str, MessageSender] = {
        "email": EmailSender(SmtpClient()),
        "sms": SmsSender(),
        "memory": InMemorySender(),
    }
    if channel not in senders:
        raise ValueError(f"unknown channel {channel!r}; choose from {sorted(senders)}")
    return OrderNotifier(senders[channel])


def main() -> None:
    bad = OrderNotifierBad()
    bad.order_shipped("ada@example.com", "A-1")
    print("BEFORE:", bad.client.outbox)

    smtp = SmtpClient()
    OrderNotifier(EmailSender(smtp)).order_shipped("ada@example.com", "A-2")
    print("AFTER (email):", smtp.outbox)

    sms = SmsSender()
    OrderNotifier(sms).order_delivered("+1-555-0100", "A-3")
    print("AFTER (sms):  ", sms.sent)

    fake = InMemorySender()
    OrderNotifier(fake).order_shipped("test@example.com", "T-1")
    print("AFTER (test): ", fake.messages)


if __name__ == "__main__":
    main()
