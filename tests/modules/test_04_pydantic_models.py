"""Tests for module 04_pydantic_models.

Pattern used throughout: valid input -> check the typed result; invalid input -> check
pydantic's machine-readable error ``type`` and ``loc`` (stable), not the English message.

Run all:        python -m pytest tests/modules/test_04_pydantic_models.py
Run one lesson: python -m pytest tests/modules/test_04_pydantic_models.py -k field_constraints
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import ValidationError

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "04_pydantic_models" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"pyd_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # pydantic and @dataclass both need this
    spec.loader.exec_module(module)
    return module


basics = load_lesson("model_basics")
fields = load_lesson("field_constraints")
validators = load_lesson("custom_validators")
nested = load_lesson("nested_and_serialization")
settings_lesson = load_lesson("settings_and_config")
practice = load_lesson("pydantic_in_practice")


def error_map(err: ValidationError) -> dict[tuple[Any, ...], str]:
    """{loc: type} for every error: e.g. {("price",): "greater_than_equal"}."""
    return {tuple(e["loc"]): e["type"] for e in err.errors()}


# --- 1. model basics ------------------------------------------------------------------


def test_model_basics_coerces_safe_conversions() -> None:
    user = basics.parse_user(
        {"id": "42", "name": "Ada", "email": "a@b.c", "signup_date": "2026-01-31"}
    )
    assert user.id == 42
    assert user.signup_date == date(2026, 1, 31)
    assert user.is_active is True
    assert user.roles == ["reader"]


def test_model_basics_reports_every_error_at_once() -> None:
    with pytest.raises(ValidationError) as excinfo:
        basics.parse_user({"id": "abc"})
    assert error_map(excinfo.value) == {
        ("id",): "int_parsing",
        ("name",): "missing",
        ("email",): "missing",
    }
    assert basics.describe_errors(excinfo.value)[1] == "name: Field required"


def test_model_basics_mutable_defaults_are_not_shared() -> None:
    a = basics.parse_user({"id": 1, "name": "A", "email": "a@x"})
    b = basics.parse_user({"id": 2, "name": "B", "email": "b@x"})
    a.tags.append("vip")
    assert b.tags == []


def test_model_basics_json_round_trip() -> None:
    user = basics.parse_user({"id": 7, "name": "Grace", "email": "g@x", "tags": ["admin"]})
    assert basics.parse_user_json(user.model_dump_json()) == user
    assert json.loads(user.model_dump_json(include={"id"})) == {"id": 7}


def test_model_basics_dataclass_does_not_validate() -> None:
    record = basics.UserRecord(id="42", name="Ada")
    assert record.id == "42"  # the BEFORE problem: still a str


# --- 2. field constraints -------------------------------------------------------------


VALID_PRODUCT = {"sku": "TSH-0042", "name": "Tee", "price": "19.99"}


def test_field_constraints_valid_product_and_defaults() -> None:
    product = fields.parse_product({**VALID_PRODUCT, "name": "  Tee  ", "size": "L"})
    assert product.name == "Tee"  # whitespace stripped
    assert product.price == Decimal("19.99")
    assert product.size is fields.Size.LARGE
    assert (product.stock, product.status, product.tags) == (0, "draft", [])


@pytest.mark.parametrize(
    ("override", "loc", "error_type"),
    [
        ({"sku": "tsh-42"}, "sku", "string_pattern_mismatch"),
        ({"name": "T"}, "name", "string_too_short"),
        ({"price": "-0.01"}, "price", "greater_than_equal"),
        ({"price": "1.999"}, "price", "decimal_max_places"),
        ({"stock": 100_001}, "stock", "less_than_equal"),
        ({"status": "deleted"}, "status", "literal_error"),
        ({"size": "XL"}, "size", "enum"),
        ({"tags": list("abcdef")}, "tags", "too_long"),
        ({"prise": 9.99}, "prise", "extra_forbidden"),
    ],
)
def test_field_constraints_rejections(override: dict[str, Any], loc: str, error_type: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        fields.parse_product({**VALID_PRODUCT, **override})
    assert fields.error_types(excinfo.value) == {loc: error_type}


def test_field_constraints_strict_mode_refuses_coercion() -> None:
    assert fields.StrictCounter.model_validate({"count": 3, "label": "x"}).count == 3
    with pytest.raises(ValidationError) as excinfo:
        fields.StrictCounter.model_validate({"count": "3", "label": "x"})
    assert fields.error_types(excinfo.value) == {"count": "int_type"}


# --- 3. custom validators -------------------------------------------------------------


GOOD_SIGNUP = {
    "username": "ada",
    "password": "longenough1",  # pragma: allowlist secret
    "password_confirm": "longenough1",  # pragma: allowlist secret
    "country": "gb",
}


def test_custom_validators_normalise_input() -> None:
    form = validators.SignupForm.model_validate({**GOOD_SIGNUP, "username": "  AdaL  "})
    assert form.username == "adal"  # before-validator stripped + lowercased
    assert form.country == "GB"  # reusable CountryCode type uppercased
    assert "longenough1" not in repr(form)  # SecretStr hides it


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"username": "ada!"}, "letters and digits"),
        (
            {"password": "short", "password_confirm": "short"},  # pragma: allowlist secret
            "at least 8",
        ),
        ({"country": "XX"}, "unknown country"),
        ({"password_confirm": "different1"}, "passwords do not match"),  # pragma: allowlist secret
    ],
)
def test_custom_validators_rejections(override: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        validators.SignupForm.model_validate({**GOOD_SIGNUP, **override})


def test_custom_validators_model_validator_skipped_when_fields_fail() -> None:
    # After-mode model validators only run once every field is valid: one clear error.
    with pytest.raises(ValidationError) as excinfo:
        validators.SignupForm.model_validate({**GOOD_SIGNUP, "username": "x"})
    assert error_map(excinfo.value) == {("username",): "string_too_short"}


def test_custom_validators_booking_computed_fields() -> None:
    booking = validators.Booking.model_validate(
        {
            "guest": "Ada",
            "check_in": "2026-07-01",
            "check_out": "2026-07-04",
            "nightly_rate": "120.00",
        }
    )
    assert booking.nights == 3
    assert booking.model_dump()["total"] == Decimal("360.00")


def test_custom_validators_booking_dates_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="check_out must be after check_in"):
        validators.Booking.model_validate(
            {
                "guest": "Ada",
                "check_in": "2026-07-04",
                "check_out": "2026-07-04",
                "nightly_rate": "99.00",
            }
        )


# --- 4. nested models and serialization ------------------------------------------------


def test_nested_and_serialization_parses_whole_tree() -> None:
    order = nested.order_from_api(nested.SAMPLE_PAYLOAD)
    assert order.customer.address.city == "London"
    assert order.items[1].quantity == 1  # "1" coerced inside a nested list
    assert order.total == Decimal("48.48")


def test_nested_and_serialization_error_path_points_into_the_tree() -> None:
    payload = json.loads(json.dumps(nested.SAMPLE_PAYLOAD))  # deep copy
    payload["items"][1]["quantity"] = 0
    with pytest.raises(ValidationError) as excinfo:
        nested.order_from_api(payload)
    assert error_map(excinfo.value) == {("items", 1, "quantity"): "greater_than"}


def test_nested_and_serialization_accepts_snake_case_too() -> None:
    item = nested.LineItem.model_validate(
        {"product_id": "X-1", "quantity": 1, "unit_price": "2.50"}
    )
    assert item.model_dump(mode="json") == {"productId": "X-1", "quantity": 1, "unitPrice": "2.50"}


def test_nested_and_serialization_api_output() -> None:
    out = nested.order_to_api(nested.order_from_api(nested.SAMPLE_PAYLOAD))
    assert out["orderId"] == "ORD-1001"
    assert out["placedAt"] == "2026-11-29T10:15:00Z"  # datetime -> ISO string
    assert out["items"][0]["unitPrice"] == "19.99"  # Decimal -> string, no float rounding
    assert "notes" not in out  # exclude_none
    assert "email" not in out["customer"]
    assert nested.order_from_api(out) == nested.order_from_api(nested.SAMPLE_PAYLOAD)


def test_nested_and_serialization_frozen_and_copy() -> None:
    order = nested.order_from_api(nested.SAMPLE_PAYLOAD)
    with pytest.raises(ValidationError, match="frozen"):
        order.notes = "x"
    updated = order.model_copy(update={"notes": "ring twice"})
    assert (updated.notes, order.notes) == ("ring twice", None)
    assert hash(order.customer.address)  # frozen models are hashable


def test_nested_and_serialization_json_schema_uses_aliases() -> None:
    schema = nested.Order.model_json_schema()
    assert schema["required"] == ["orderId", "placedAt", "customer", "items"]
    assert schema["properties"]["items"]["minItems"] == 1


# --- 5. settings -------------------------------------------------------------------------


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove any real LPE_* variables so tests don't depend on the developer's shell."""
    for key in [k for k in os.environ if k.startswith("LPE_")]:
        monkeypatch.delenv(key)
    return monkeypatch


def test_settings_and_config_api_key_is_required(clean_env: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError) as excinfo:
        settings_lesson.load_settings()
    assert error_map(excinfo.value) == {("api_key",): "missing"}


def test_settings_and_config_reads_and_converts_env(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LPE_API_KEY", "k-123")
    clean_env.setenv("LPE_DEBUG", "true")
    clean_env.setenv("LPE_ALLOWED_HOSTS", '["a.com", "b.com"]')
    clean_env.setenv("LPE_DATABASE__PORT", "6543")

    settings = settings_lesson.load_settings()
    assert settings.debug is True
    assert settings.allowed_hosts == ["a.com", "b.com"]
    assert settings.database.port == 6543
    assert settings.api_key.get_secret_value() == "k-123"
    assert "k-123" not in repr(settings)


def test_settings_and_config_env_beats_env_file(
    clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LPE_API_KEY=from-file\nLPE_LOG_LEVEL=DEBUG\n", encoding="utf-8")
    clean_env.setenv("LPE_LOG_LEVEL", "ERROR")

    settings = settings_lesson.load_settings(env_file)
    assert settings.api_key.get_secret_value() == "from-file"  # only in the file
    assert settings.log_level == "ERROR"  # env var wins over the file


def test_settings_and_config_init_args_beat_everything(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LPE_DEBUG", "true")
    settings = settings_lesson.AppSettings(api_key="direct", debug=False)
    assert settings.debug is False


def test_settings_and_config_invalid_value_fails_fast(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LPE_API_KEY", "k")
    clean_env.setenv("LPE_LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError) as excinfo:
        settings_lesson.load_settings()
    assert error_map(excinfo.value) == {("log_level",): "literal_error"}


def test_settings_and_config_database_url_hides_password() -> None:
    db = settings_lesson.DatabaseSettings(password="pw")
    assert db.url() == "postgresql://app:***@localhost:5432/app"
    assert db.url(hide_password=False).endswith("app:pw@localhost:5432/app")


def test_settings_and_config_env_example_matches_settings() -> None:
    """The committed template must only use variables the settings class knows about."""
    example = Path(__file__).resolve().parents[2] / ".env.example"
    keys = {
        line.split("=", 1)[0]
        for line in example.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    }
    known = {f"LPE_{name.upper()}" for name in settings_lesson.AppSettings.model_fields}
    known |= {
        f"LPE_DATABASE__{name.upper()}" for name in settings_lesson.DatabaseSettings.model_fields
    }
    assert keys <= known


# --- 6. pydantic in practice ------------------------------------------------------------


def test_pydantic_in_practice_partial_success() -> None:
    report = practice.parse_events(practice.SAMPLE_BATCH)
    assert [type(e).__name__ for e in report.events] == [
        "PaymentSucceeded",
        "PaymentFailed",
        "RefundIssued",
    ]
    assert not report.ok
    assert len(report.errors) == 3
    assert report.errors[0].startswith("event[3] payment.succeeded.amount")
    assert report.errors[2].startswith("event[4] <event>")


def test_pydantic_in_practice_discriminator_picks_the_model() -> None:
    event = practice.EVENT_ADAPTER.validate_python(practice.SAMPLE_BATCH[1])
    assert isinstance(event, practice.PaymentFailed)
    assert event.reason == "card_declined"


def test_pydantic_in_practice_missing_type_is_reported() -> None:
    report = practice.parse_events([{"event_id": "x", "created_at": "2026-01-01T00:00:00Z"}])
    assert report.events == []
    assert "Unable to extract tag" in report.errors[0]


def test_pydantic_in_practice_describe_and_revenue() -> None:
    events = practice.parse_events(practice.SAMPLE_BATCH[:3]).events
    assert [practice.describe(e) for e in events] == [
        "pay_1: received 50.00 USD",
        "pay_2: FAILED (card_declined)",
        "pay_1: refunded 12.50 USD",
    ]
    assert practice.net_revenue(events) == {"USD": Decimal("37.50")}


def test_pydantic_in_practice_empty_batch_is_ok() -> None:
    assert practice.parse_events([]).ok


# --- Every lesson's demo runs without errors ------------------------------------------


@pytest.mark.parametrize("lesson", [basics, fields, validators, nested, settings_lesson, practice])
def test_lesson_demo_runs(
    lesson: ModuleType, clean_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()
