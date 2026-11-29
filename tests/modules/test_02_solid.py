"""Tests for module 02_solid.

Each SOLID lesson has a BEFORE (violation) and AFTER (fixed) version. Tests show both:
what goes wrong in the BEFORE code, and that the AFTER code is easy to test with fakes.

Run all:        python -m pytest tests/modules/test_02_solid.py
Run one lesson: python -m pytest tests/modules/test_02_solid.py -k liskov
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "02_solid" / "src"


def load_lesson(name: str) -> ModuleType:
    module_name = f"solid_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # required by @dataclass
    spec.loader.exec_module(module)
    return module


srp = load_lesson("single_responsibility")
ocp = load_lesson("open_closed")
lsp = load_lesson("liskov_substitution")
isp = load_lesson("interface_segregation")
dip = load_lesson("dependency_inversion")
practice = load_lesson("solid_in_practice")


# --- S: single responsibility ---------------------------------------------------------


def make_invoice() -> Any:
    return srp.Invoice("INV-1", [srp.LineItem("Book", 10.0, 2), srp.LineItem("Pen", 1.5, 4)])


def test_single_responsibility_invoice_math_needs_no_io() -> None:
    invoice = make_invoice()
    assert invoice.subtotal == 26.0
    assert invoice.tax == 4.68
    assert invoice.total == 30.68


def test_single_responsibility_formatter_is_pure() -> None:
    text = srp.InvoiceTextFormatter().render(make_invoice())
    assert text.splitlines()[0] == "INVOICE INV-1"
    assert "Pen x4 @ 1.50" in text
    assert text.splitlines()[-1] == "TOTAL 30.68"


def test_single_responsibility_store_writes_file(tmp_path: Path) -> None:
    path = srp.InvoiceFileStore(tmp_path / "out").save("INV-9", "hello")
    assert path.read_text(encoding="utf-8") == "hello"


def test_single_responsibility_service_coordinates(tmp_path: Path) -> None:
    service = srp.InvoiceService(
        srp.InvoiceTextFormatter(), srp.InvoiceFileStore(tmp_path), srp.InvoiceEmailComposer()
    )
    path, email = service.issue(make_invoice(), "ada@example.com")
    assert path.name == "INV-1.txt"
    assert email.startswith("To: ada@example.com\nSubject: Invoice INV-1")
    assert "TOTAL 30.68" in email


def test_single_responsibility_bad_version_gives_same_total(tmp_path: Path) -> None:
    bad = srp.InvoiceManagerBad("INV-1", [("Book", 10.0, 2), ("Pen", 1.5, 4)])
    assert bad.total() == 30.68  # same answer, but testing it drags in files/email too
    assert bad.save(tmp_path).exists()


# --- O: open/closed -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("customer", "expected"), [("regular", 200.0), ("premium", 180.0), ("vip", 160.0)]
)
def test_open_closed_before_and_after_agree(customer: str, expected: float) -> None:
    assert 200 - ocp.calculate_discount_bad(customer, 200) == expected
    assert ocp.checkout_for(customer).final_price(200) == expected


def test_open_closed_unknown_customer() -> None:
    with pytest.raises(ValueError):
        ocp.calculate_discount_bad("student", 100)
    with pytest.raises(ValueError):
        ocp.checkout_for("nobody")


def test_open_closed_extend_without_modifying(monkeypatch: pytest.MonkeyPatch) -> None:
    fresh = {k: v for k, v in ocp.DISCOUNTS.items() if k != "student"}
    monkeypatch.setattr(ocp, "DISCOUNTS", fresh)  # isolate the global registry
    ocp.register_discount("student", ocp.ThresholdDiscount(threshold=50, flat_off=15))
    assert ocp.checkout_for("student").final_price(200) == 185
    assert ocp.checkout_for("student").final_price(40) == 40
    with pytest.raises(ValueError):
        ocp.register_discount("student", ocp.NoDiscount())


def test_open_closed_any_policy_object_works() -> None:
    class HalfPrice:  # written "later", no inheritance needed
        def discount(self, amount: float) -> float:
            return amount / 2

    assert ocp.Checkout(HalfPrice()).final_price(80) == 40


def test_open_closed_validation() -> None:
    with pytest.raises(ValueError):
        ocp.PercentageDiscount(150)
    with pytest.raises(ValueError):
        ocp.Checkout(ocp.NoDiscount()).final_price(-1)
    assert ocp.ThresholdDiscount(10, flat_off=50).discount(20) == 20  # never below zero


# --- L: Liskov substitution -----------------------------------------------------------


def test_liskov_square_breaks_rectangle_contract() -> None:
    assert lsp.width_change_behaves_correctly(lsp.RectangleBad(2, 5)) is True
    assert lsp.width_change_behaves_correctly(lsp.SquareBad(5)) is False  # the violation


def test_liskov_penguin_breaks_bird_contract() -> None:
    with pytest.raises(NotImplementedError):
        lsp.make_birds_fly_bad([lsp.BirdBad(), lsp.PenguinBad()])


def test_liskov_immutable_shapes() -> None:
    rect = lsp.Rectangle(2, 5)
    wider = rect.with_width(10)
    assert wider.area() == 50
    assert rect.area() == 10  # original unchanged
    assert lsp.Square(3).with_side(4).area() == 16
    assert lsp.total_area([lsp.Rectangle(2, 5), lsp.Square(3)]) == 19


def test_liskov_every_bird_can_move() -> None:
    birds = [lsp.Sparrow("Jack"), lsp.Penguin("Pingu")]
    assert lsp.move_all(birds) == ["Jack flies", "Pingu swims"]
    assert lsp.fly_all([lsp.Sparrow("Jack")]) == ["Jack flies"]
    assert not hasattr(lsp.Penguin("Pingu"), "fly")  # no false promise to break


# --- I: interface segregation ---------------------------------------------------------


def test_interface_segregation_fat_interface_forces_fake_methods() -> None:
    bad = isp.BasicPrinterBad()
    assert bad.print_document("x") == "printed: x"
    with pytest.raises(NotImplementedError):
        bad.scan_document("x")
    with pytest.raises(NotImplementedError):
        bad.fax_document("x", "123")


def test_interface_segregation_small_roles() -> None:
    assert isp.print_all(isp.SimplePrinter(), ["a", "b"]) == ["printed: a", "printed: b"]
    assert isp.digitize(isp.DeskScanner(), ["c"]) == ["scanned: c"]
    assert not hasattr(isp.SimplePrinter(), "scan_document")


def test_interface_segregation_big_device_fits_every_role() -> None:
    machine = isp.OfficeMachine()
    assert isp.print_all(machine, ["a"]) == ["office printed: a"]
    assert isp.digitize(machine, ["a"]) == ["office scanned: a"]
    assert isp.archive_documents(machine, ["a"]) == ["office scanned: a + office printed: a"]
    assert machine.fax_document("a", "123") == "office faxed a to 123"


# --- D: dependency inversion ----------------------------------------------------------


def test_dependency_inversion_notifier_with_fake() -> None:
    fake = dip.InMemorySender()
    notifier = dip.OrderNotifier(fake)
    notifier.order_shipped("ada@example.com", "A-1")
    notifier.order_delivered("ada@example.com", "A-1")
    assert fake.messages == [
        ("ada@example.com", "Order A-1 is on its way"),
        ("ada@example.com", "Order A-1 was delivered"),
    ]


def test_dependency_inversion_same_policy_any_channel() -> None:
    smtp = dip.SmtpClient("mail.test")
    dip.OrderNotifier(dip.EmailSender(smtp)).order_shipped("a@b.c", "A-2")
    assert smtp.outbox == ["[mail.test] a@b.c | Order update | Order A-2 is on its way"]

    sms = dip.SmsSender()
    dip.OrderNotifier(sms).order_shipped("+1555", "A-3")
    assert sms.sent == ["SMS +1555: Order A-3 is on its way"]


def test_dependency_inversion_composition_root() -> None:
    assert isinstance(dip.build_notifier("sms").sender, dip.SmsSender)
    assert isinstance(dip.build_notifier("email").sender, dip.EmailSender)
    with pytest.raises(ValueError, match="unknown channel"):
        dip.build_notifier("pigeon")


def test_dependency_inversion_bad_version_is_hard_wired() -> None:
    bad = dip.OrderNotifierBad()
    assert isinstance(bad.client, dip.SmtpClient)  # no way to pass in a fake
    bad.order_shipped("a@b.c", "A-1")
    assert len(bad.client.outbox) == 1


# --- SOLID in practice ----------------------------------------------------------------


def make_service() -> tuple[Any, Any, Any, Any]:
    gateway = practice.FakePaymentGateway()
    orders = practice.InMemoryOrderRepository()
    notifier = practice.RecordingNotifier()
    service = practice.CheckoutService(practice.PricingEngine(), gateway, orders, notifier)
    return service, gateway, orders, notifier


def test_solid_in_practice_happy_path() -> None:
    service, gateway, orders, notifier = make_service()
    cart = [practice.CartItem("BOOK", 12.50, 2), practice.CartItem("PEN", 1.0, 3)]
    order = service.checkout(cart, "ada@example.com", "tok_visa")

    assert order.order_id == "ORD-0001"
    assert order.total == 28.0
    assert gateway.charges == [(28.0, "tok_visa")]
    assert orders.get("ORD-0001") == order
    assert notifier.sent == [("ada@example.com", "Thanks! Order ORD-0001 total 28.00")]


def test_solid_in_practice_declined_payment_saves_nothing() -> None:
    service, _, orders, notifier = make_service()
    with pytest.raises(practice.PaymentDeclinedError):
        service.checkout([practice.CartItem("BOOK", 10)], "a@b.c", "tok_declined")
    assert orders.get("ORD-0001") is None
    assert notifier.sent == []


def test_solid_in_practice_errors_share_a_base_class() -> None:
    service, *_ = make_service()
    with pytest.raises(practice.CheckoutError):
        service.checkout([], "a@b.c", "tok_visa")
    with pytest.raises(ValueError):
        practice.CartItem("BOOK", 10, 0)


def test_solid_in_practice_pricing_rules_compose() -> None:
    items = (practice.CartItem("BOOK", 12.50, 2), practice.CartItem("PEN", 1.00, 10))
    assert practice.PricingEngine().price(items) == 35.0
    assert practice.PricingEngine([practice.BulkItemRule(10)]).price(items) == 34.0
    engine = practice.PricingEngine([practice.BulkItemRule(10), practice.PercentOffRule(5)])
    assert engine.price(items) == 32.3


def test_solid_in_practice_new_rule_plugs_in() -> None:
    class FreeShippingThreshold:  # a brand-new rule; no existing code edited
        def apply(self, items: tuple[object, ...], running_total: float) -> float:
            return running_total if running_total >= 50 else running_total + 4.99

    engine = practice.PricingEngine([FreeShippingThreshold()])
    assert engine.price((practice.CartItem("PEN", 1.0),)) == 5.99


def test_solid_in_practice_composition_root() -> None:
    order = practice.build_demo_service().checkout(
        [practice.CartItem("BOOK", 12.50, 2), practice.CartItem("PEN", 1.00, 10)],
        "ada@example.com",
        "tok_visa",
    )
    assert order.total == 32.3


# --- Every lesson's demo runs without errors ------------------------------------------


@pytest.mark.parametrize("lesson", [srp, ocp, lsp, isp, dip, practice])
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
