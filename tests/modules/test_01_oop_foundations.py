"""Tests for module 01_oop_foundations.

The module folder name starts with a digit, so each lesson is loaded from its file path.
Lessons are registered in ``sys.modules`` before running, which ``@dataclass`` requires.

Run all:        python -m pytest tests/modules/test_01_oop_foundations.py
Run one lesson: python -m pytest tests/modules/test_01_oop_foundations.py -k inheritance
"""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "01_oop_foundations" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"oop_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


classes = load_lesson("classes_and_objects")
encapsulation = load_lesson("encapsulation")
class_static = load_lesson("class_and_static_methods")
inheritance = load_lesson("inheritance")
polymorphism = load_lesson("polymorphism")
composition = load_lesson("composition")
special = load_lesson("special_methods")
dc = load_lesson("dataclasses_and_enums")


# --- Lesson 1: classes and objects ----------------------------------------------------


def test_classes_deposit_withdraw_and_history() -> None:
    account = classes.BankAccount("Alice", 100)
    assert account.deposit(50) == 150
    assert account.withdraw(30) == 120
    assert account.history == ["deposit 50.00", "withdraw 30.00"]


def test_classes_instances_have_separate_state() -> None:
    a = classes.BankAccount("A")
    b = classes.BankAccount("B")
    a.deposit(10)
    assert b.balance == 0
    assert b.history == []


def test_classes_validation() -> None:
    account = classes.BankAccount("A", 10)
    with pytest.raises(classes.InsufficientFundsError):
        account.withdraw(11)
    with pytest.raises(ValueError):
        account.deposit(0)
    with pytest.raises(ValueError):
        classes.BankAccount("A", -1)


def test_classes_class_attribute_is_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    account = classes.BankAccount("A", 100)
    assert account.projected_interest() == 2.0
    monkeypatch.setattr(classes.BankAccount, "interest_rate", 0.10)
    assert account.projected_interest() == 10.0


def test_classes_repr_and_str() -> None:
    account = classes.BankAccount("Ada", 1234.5)
    assert repr(account) == "BankAccount(owner='Ada', balance=1234.5)"
    assert str(account) == "Ada's account: 1,234.50"


# --- Lesson 2: encapsulation ----------------------------------------------------------


def test_encapsulation_temperature_properties() -> None:
    t = encapsulation.Temperature(100)
    assert t.fahrenheit == 212
    t.fahrenheit = 32
    assert t.celsius == pytest.approx(0)


def test_encapsulation_setter_validates() -> None:
    with pytest.raises(ValueError):
        encapsulation.Temperature(-300)  # validated in __init__ via the setter
    t = encapsulation.Temperature(0)
    with pytest.raises(ValueError):
        t.celsius = -274
    assert t.celsius == 0  # invalid assignment left the object unchanged


def test_encapsulation_read_only_and_password() -> None:
    user = encapsulation.User("ada", "correct horse")
    assert user.username == "ada"
    with pytest.raises(AttributeError):
        user.username = "grace"
    assert user.check_password("correct horse")
    assert not user.check_password("wrong")
    assert "correct horse" not in vars(user).values()  # never stored in plain text


def test_encapsulation_change_password() -> None:
    user = encapsulation.User("ada", "old-password")
    with pytest.raises(PermissionError):
        user.change_password("nope", "new-password")
    with pytest.raises(ValueError):
        user.change_password("old-password", "short")
    user.change_password("old-password", "new-password")
    assert user.check_password("new-password")


def test_encapsulation_name_mangling() -> None:
    user = encapsulation.User("ada", "secret-123")
    assert not hasattr(user, "__password_hash")
    assert hasattr(user, "_User__password_hash")


# --- Lesson 3: class and static methods -----------------------------------------------


def test_class_and_static_alternative_constructor() -> None:
    d = class_static.SimpleDate.from_iso("2024-02-29")
    assert (d.year, d.month, d.day) == (2024, 2, 29)
    assert d.isoformat() == "2024-02-29"


@pytest.mark.parametrize("text", ["2023-02-29", "2024-13-01", "2024-04-31", "not-a-date", "2024"])
def test_class_and_static_rejects_invalid_dates(text: str) -> None:
    with pytest.raises(ValueError):
        class_static.SimpleDate.from_iso(text)


@pytest.mark.parametrize(
    ("year", "leap"), [(2024, True), (2023, False), (1900, False), (2000, True)]
)
def test_class_and_static_leap_year(year: int, leap: bool) -> None:
    assert class_static.SimpleDate.is_leap_year(year) is leap


def test_class_and_static_classmethod_respects_subclass() -> None:
    class MyDate(class_static.SimpleDate):  # type: ignore[misc, name-defined]
        pass

    d = MyDate.from_iso("2026-01-31")
    assert type(d) is MyDate
    assert repr(d) == "MyDate(2026, 1, 31)"


def test_class_and_static_class_level_counter() -> None:
    class_static.Pizza.reset_count()
    class_static.Pizza.margherita()
    class_static.Pizza(["mushroom"])
    assert class_static.Pizza.created_count == 2


def test_class_and_static_pizza_copies_input() -> None:
    toppings = ["cheese"]
    pizza = class_static.Pizza(toppings)
    toppings.append("pineapple")
    assert pizza.toppings == ["cheese"]


# --- Lesson 4: inheritance (originally src/learn/oops_concept/inheritance.py) -----------


def test_inheritance_dog_inherits_animal() -> None:
    dog = inheritance.Dog("Buddy")
    assert dog.species == "Dog"
    assert dog.name == "Buddy"
    assert dog.make_sound() == "Woof!"
    assert isinstance(dog, inheritance.Animal)


def test_inheritance_animal_is_abstract() -> None:
    with pytest.raises(TypeError):
        inheritance.Animal("Generic", "Unknown")


def test_inheritance_child_missing_abstract_method_cannot_be_created() -> None:
    class Cow(inheritance.Animal):  # type: ignore[misc, name-defined]
        pass

    with pytest.raises(TypeError):
        Cow("Daisy", "Cow")


def test_inheritance_overriding_and_super() -> None:
    assert inheritance.Dog("Buddy").describe() == "Buddy the Dog says Woof!"
    assert inheritance.Cat("Tom").describe() == "Tom the Cat says Meow! (and ignores you)"
    assert inheritance.Dog("Buddy").fetch() == "Buddy fetches the ball"


def test_inheritance_multi_level_and_mro() -> None:
    puppy = inheritance.Puppy("Rex")
    assert puppy.make_sound() == "Yip!"
    assert puppy.species == "Dog"  # inherited from Dog.__init__
    assert issubclass(inheritance.Puppy, inheritance.Animal)
    names = [cls.__name__ for cls in inheritance.Puppy.__mro__]
    assert names[:3] == ["Puppy", "Dog", "Animal"]


def test_inheritance_tricks_default_not_shared() -> None:
    a, b = inheritance.Dog("A"), inheritance.Dog("B")
    a.tricks.append("sit")
    assert b.tricks == []


# --- Lesson 5: polymorphism -----------------------------------------------------------


def test_polymorphism_shapes() -> None:
    rect = polymorphism.Rectangle(3, 4)
    circle = polymorphism.Circle(1)
    assert rect.area() == 12
    assert rect.perimeter() == 14
    assert circle.area() == pytest.approx(3.14159, rel=1e-4)
    assert polymorphism.total_area([rect, circle]) == pytest.approx(12 + 3.14159, rel=1e-4)
    assert rect.summary() == "Rectangle: area=12.00, perimeter=14.00"


def test_polymorphism_new_shape_needs_no_changes_elsewhere() -> None:
    class Square(polymorphism.Shape):  # type: ignore[misc, name-defined]
        def __init__(self, side: float) -> None:
            self.side = side

        def area(self) -> float:
            return self.side**2

        def perimeter(self) -> float:
            return 4 * self.side

    assert polymorphism.total_area([Square(2), polymorphism.Rectangle(1, 1)]) == 5


def test_polymorphism_duck_typing_with_protocol() -> None:
    class FakeNotifier:  # no inheritance: just has the right method
        def send(self, message: str) -> str:
            return f"fake: {message}"

    results = polymorphism.notify_all(
        [polymorphism.EmailNotifier("a@b.c"), polymorphism.SmsNotifier("123"), FakeNotifier()],
        "hi",
    )
    assert results == ["email to a@b.c: hi", "sms to 123: hi", "fake: hi"]


def test_polymorphism_builtin_len() -> None:
    assert polymorphism.describe_length("abc") == "str of length 3"
    assert polymorphism.describe_length(42) == "int has no length"


# --- Lesson 6: composition ------------------------------------------------------------


def test_composition_delegates_to_engine() -> None:
    assert composition.Car("Roadster", composition.PetrolEngine(180)).start() == "Roadster: vroom"
    assert composition.Car("Volt", composition.ElectricEngine(150)).start() == "Volt: hum"


def test_composition_swap_parts_at_runtime() -> None:
    car = composition.Car("Roadster", composition.PetrolEngine(180))
    car.swap_engine(composition.ElectricEngine(300))
    assert car.start() == "Roadster: hum"
    assert car.engine.horsepower == 300


def test_composition_optional_part() -> None:
    car = composition.Car("Roadster", composition.PetrolEngine(180), composition.FuelTank(50))
    assert car.refuel(30) == 30
    assert car.refuel(30) == 50  # capped at capacity
    with pytest.raises(RuntimeError):
        composition.Car("Volt", composition.ElectricEngine(150)).refuel(10)


def test_composition_dependency_injection_with_fake() -> None:
    fake = composition.FakeEngine()
    car = composition.Car("Test", fake)
    assert car.start() == "Test: fake"
    assert fake.started


# --- Lesson 7: special methods --------------------------------------------------------


def test_special_methods_money_arithmetic_and_equality() -> None:
    Money = special.Money
    assert Money("19.99") + Money("1.60") == Money("21.59")
    assert Money("5") - Money("1.25") == Money("3.75")
    assert Money("0.10") + Money("0.20") == Money("0.30")  # exact, unlike floats
    assert Money("5") == Money("5.00")
    assert Money("5") != Money("5", "EUR")
    assert Money("5").amount == Decimal("5.00")


def test_special_methods_money_ordering_and_hashing() -> None:
    Money = special.Money
    assert Money("1") < Money("2") <= Money("2") < Money("3")
    assert Money("3") > Money("1")  # provided by total_ordering
    assert sorted([Money("3"), Money("1"), Money("2")]) == [Money("1"), Money("2"), Money("3")]
    assert len({Money("1"), Money("1.00"), Money("2")}) == 2


def test_special_methods_money_errors() -> None:
    Money = special.Money
    with pytest.raises(ValueError):
        Money("1", "USD") + Money("1", "EUR")
    with pytest.raises(TypeError):
        Money("1") + 1  # NotImplemented → TypeError
    assert (Money("1") == 1) is False


def test_special_methods_money_is_immutable() -> None:
    m = special.Money("1")
    with pytest.raises(AttributeError):
        m.amount = Decimal("2")
    with pytest.raises(AttributeError):
        m.extra = 1  # __slots__ blocks new attributes


def test_special_methods_money_display() -> None:
    assert repr(special.Money("1234.5")) == "Money('1234.50', 'USD')"
    assert str(special.Money("1234.5", "eur")) == "1,234.50 EUR"


def test_special_methods_container_protocol() -> None:
    playlist = special.Playlist("Focus", ["A", "B"])
    playlist.add("C")
    assert len(playlist) == 3
    assert "B" in playlist
    assert "Z" not in playlist
    assert list(playlist) == ["A", "B", "C"]
    assert playlist[0] == "A"
    assert playlist[-1] == "C"
    assert repr(playlist) == "Playlist('Focus', 3 songs)"


# --- Lesson 8: dataclasses and enums --------------------------------------------------


def test_dataclasses_generated_methods() -> None:
    assert dc.Point(1, 2) == dc.Point(1, 2)
    assert repr(dc.Point(1, 2)) == "Point(x=1, y=2)"
    assert dc.Point(0, 0).distance_to(dc.Point(3, 4)) == 5


def test_dataclasses_frozen_order_and_replace() -> None:
    p = dc.Point(1, 2)
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.x = 5
    assert dataclasses.replace(p, x=5) == dc.Point(5, 2)
    assert p == dc.Point(1, 2)
    assert sorted([dc.Point(2, 1), dc.Point(1, 5), dc.Point(1, 2)])[0] == dc.Point(1, 2)
    assert len({dc.Point(1, 2), dc.Point(1, 2)}) == 1  # frozen → hashable


def test_dataclasses_post_init_validation() -> None:
    assert dc.LineItem("BOOK", 12.5, 2).subtotal == 25.0
    with pytest.raises(ValueError):
        dc.LineItem("BOOK", 12.5, 0)
    with pytest.raises(ValueError):
        dc.LineItem("BOOK", -1)


def test_dataclasses_default_factory_not_shared() -> None:
    a, b = dc.Order("A"), dc.Order("B")
    a.add_item(dc.LineItem("PEN", 1.99))
    assert b.items == []


def test_dataclasses_order_total_and_state_machine() -> None:
    order = dc.Order("A-1")
    order.add_item(dc.LineItem("BOOK", 12.50, 2))
    order.add_item(dc.LineItem("PEN", 1.99))
    assert order.total == 26.99
    assert order.status is dc.OrderStatus.PENDING

    order.advance_to(dc.OrderStatus.PAID)
    with pytest.raises(ValueError):
        order.add_item(dc.LineItem("X", 1))
    with pytest.raises(ValueError):
        order.advance_to(dc.OrderStatus.DELIVERED)  # can't skip SHIPPED
    order.advance_to(dc.OrderStatus.SHIPPED)
    order.advance_to(dc.OrderStatus.DELIVERED)
    assert order.status == "delivered"  # StrEnum compares equal to its string value


def test_dataclasses_enums() -> None:
    assert dc.OrderStatus("paid") is dc.OrderStatus.PAID
    assert [s.value for s in dc.OrderStatus] == ["pending", "paid", "shipped", "delivered"]
    assert dc.Priority(3) is dc.Priority.HIGH
    assert dc.Priority.HIGH.name == "HIGH"
    with pytest.raises(ValueError):
        dc.OrderStatus("lost")


# --- Every lesson's demo runs without errors ------------------------------------------


@pytest.mark.parametrize(
    "lesson",
    [classes, encapsulation, class_static, inheritance, polymorphism, composition, special, dc],
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
