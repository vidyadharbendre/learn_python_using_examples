"""Tests for lpe.common, the shared building blocks used by the capstones."""

from __future__ import annotations

import asyncio
import io
import json
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import structlog

from lpe.common import errors
from lpe.common.config import AppSettings, load_settings
from lpe.common.di import Container
from lpe.common.logging import configure_logging, get_logger
from lpe.common.retry import RetryPolicy, aretry_call, retry_call, retrying
from lpe.common.time import FixedClock, SystemClock
from lpe.common.typing import JSONObject

# --- errors ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cls", "code", "status", "retryable"),
    [
        (errors.AppError, "app_error", 500, False),
        (errors.ValidationFailed, "validation_failed", 422, False),
        (errors.NotFound, "not_found", 404, False),
        (errors.Conflict, "conflict", 409, False),
        (errors.ConfigurationError, "configuration_error", 500, False),
        (errors.ExternalServiceError, "external_service_error", 502, True),
        (errors.Timeout, "timeout", 504, True),
    ],
)
def test_errors_have_stable_codes(
    cls: type[errors.AppError], code: str, status: int, retryable: bool
) -> None:
    err = cls("boom")
    assert (err.code, err.http_status, err.retryable) == (code, status, retryable)
    assert isinstance(err, errors.AppError)


def test_errors_to_dict_includes_details_only_when_present() -> None:
    assert errors.NotFound("no order").to_dict() == {"code": "not_found", "message": "no order"}
    detailed = errors.ValidationFailed("bad", details={"field": "qty"})
    assert detailed.to_dict() == {
        "code": "validation_failed",
        "message": "bad",
        "details": {"field": "qty"},
    }
    assert repr(detailed) == "ValidationFailed('bad')"


# --- time -----------------------------------------------------------------------------


def test_fixed_clock_moves_only_when_told() -> None:
    clock = FixedClock(datetime(2026, 11, 30, 9, 0, tzinfo=UTC))
    assert clock.now() == clock.now()
    clock.advance(90)
    clock.advance(timedelta(minutes=1))
    assert clock.now() == datetime(2026, 11, 30, 9, 2, 30, tzinfo=UTC)
    assert clock.monotonic() == 150
    clock.sleep(10)
    assert clock.monotonic() == 160
    with pytest.raises(ValueError):
        clock.advance(-1)
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 1, 1))  # naive datetimes are refused


def test_system_clock_is_aware_and_monotonic() -> None:
    clock = SystemClock()
    assert clock.now().tzinfo is not None
    first = clock.monotonic()
    assert clock.monotonic() >= first


# --- retry ----------------------------------------------------------------------------


def flaky(failures: int, error: Exception) -> tuple[list[int], Callable[[], str]]:
    calls: list[int] = []

    def func() -> str:
        calls.append(1)
        if len(calls) <= failures:
            raise error
        return "ok"

    return calls, func


def test_retry_policy_delays_grow_cap_and_jitter() -> None:
    policy = RetryPolicy(attempts=5, base_delay=1, multiplier=3, max_delay=5, jitter=0)
    assert list(policy.delays()) == [1, 3, 5, 5]
    jittered = list(
        RetryPolicy(attempts=50, base_delay=1, multiplier=1, jitter=0.5).delays(random.Random(1))
    )
    assert all(0.5 <= d <= 1.5 for d in jittered) and len(set(jittered)) > 1


@pytest.mark.parametrize("kwargs", [{"attempts": 0}, {"base_delay": -1}, {"jitter": 1.0}])
def test_retry_policy_validates(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


def test_retry_call_retries_then_succeeds() -> None:
    calls, func = flaky(2, errors.ExternalServiceError("down"))
    sleeps: list[float] = []
    seen: list[int] = []
    result = retry_call(
        func,
        RetryPolicy(attempts=3, base_delay=0.5, jitter=0),
        sleep=sleeps.append,
        on_retry=lambda attempt, _err, _delay: seen.append(attempt),
    )
    assert (result, len(calls), sleeps, seen) == ("ok", 3, [0.5, 1.0], [1, 2])


def test_retry_call_gives_up_and_reraises() -> None:
    calls, func = flaky(10, ConnectionError("down"))
    with pytest.raises(ConnectionError):
        retry_call(func, RetryPolicy(attempts=3), sleep=lambda _s: None)
    assert len(calls) == 3


@pytest.mark.parametrize(
    ("error", "policy"),
    [
        (errors.ValidationFailed("bad"), RetryPolicy()),  # non-retryable AppError
        (KeyError("bug"), RetryPolicy(retry_on=(ConnectionError,))),  # not in retry_on
        (
            ConnectionError("x"),
            RetryPolicy(retry_if=lambda e: "transient" in str(e)),
        ),  # retry_if says no
    ],
)
def test_retry_call_does_not_retry_what_cannot_recover(
    error: Exception, policy: RetryPolicy
) -> None:
    calls, func = flaky(1, error)
    with pytest.raises(type(error)):
        retry_call(func, policy, sleep=lambda _s: None)
    assert len(calls) == 1


def test_retrying_decorator_keeps_metadata() -> None:
    attempts: list[int] = []

    @retrying(RetryPolicy(attempts=2, base_delay=0), sleep=lambda _s: None)
    def fetch(n: int) -> int:
        """Fetch a number."""
        attempts.append(n)
        if len(attempts) == 1:
            raise TimeoutError
        return n * 2

    assert fetch(21) == 42
    assert (fetch.__name__, fetch.__doc__, attempts) == ("fetch", "Fetch a number.", [21, 21])


async def test_aretry_call_retries_and_never_swallows_cancellation() -> None:
    calls: list[int] = []

    async def op() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise errors.Timeout("slow")
        return "ok"

    async def no_sleep(_s: float) -> None:
        return None

    assert await aretry_call(op, RetryPolicy(attempts=3), sleep=no_sleep) == "ok"

    async def cancelled() -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await aretry_call(cancelled, RetryPolicy(attempts=5), sleep=no_sleep)


# --- config ---------------------------------------------------------------------------


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("LPE_APP_NAME", "LPE_ENVIRONMENT", "LPE_LOG_LEVEL", "LPE_LOG_JSON"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_config_priority_overrides_env_file_defaults(
    clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LPE_APP_NAME=from-file\nLPE_LOG_LEVEL=DEBUG\nLPE_LOG_JSON=true\n")
    clean_env.setenv("LPE_APP_NAME", "from-env")
    settings = load_settings(AppSettings, env_file=env_file, environment="test")
    assert (settings.app_name, settings.log_level, settings.log_json, settings.environment) == (
        "from-env",
        "DEBUG",
        True,
        "test",
    )
    assert load_settings(AppSettings).app_name == "from-env"


def test_config_errors_are_readable(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("LPE_LOG_LEVEL", "LOUD")
    with pytest.raises(errors.ConfigurationError, match="log_level"):
        load_settings(AppSettings)


def test_config_subclasses_share_the_prefix(clean_env: pytest.MonkeyPatch) -> None:
    class WorkerSettings(AppSettings):
        concurrency: int = 4

    clean_env.setenv("LPE_CONCURRENCY", "16")
    assert load_settings(WorkerSettings).concurrency == 16


# --- logging --------------------------------------------------------------------------


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    yield stream
    structlog.reset_defaults()  # global configuration: always restore it


def test_logging_json_output_with_context_and_redaction(log_stream: io.StringIO) -> None:
    configure_logging("INFO", json=True, stream=log_stream)
    log = get_logger(component="test")
    with structlog.contextvars.bound_contextvars(request_id="r-1"):
        log.info("login", user="ada", password="hunter2")  # pragma: allowlist secret
    log.debug("hidden")
    [event] = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    assert event["event"] == "login" and event["level"] == "info"
    assert (event["request_id"], event["component"], event["password"]) == ("r-1", "test", "***")
    assert event["timestamp"].endswith("Z")


def test_logging_console_output_and_levels(log_stream: io.StringIO) -> None:
    configure_logging("debug", json=False, stream=log_stream)
    get_logger().debug("details", n=1)
    assert "details" in log_stream.getvalue() and "n=1" in log_stream.getvalue()


# --- di -------------------------------------------------------------------------------


class Database:
    pass


@dataclass
class Repository:
    db: Database


def test_container_resolves_singletons_and_factories() -> None:
    container = Container()
    container.register(Database, lambda _c: Database())
    container.register(Repository, lambda c: Repository(c.resolve(Database)), singleton=False)
    first, second = container.resolve(Repository), container.resolve(Repository)
    assert first is not second  # factory: a new one each time
    assert first.db is second.db  # singleton dependency: shared


def test_container_override_restores_afterwards() -> None:
    container = Container()
    real = Database()
    container.register_instance(Database, real)
    fake = Database()
    with container.override(Database, fake):
        assert container.resolve(Database) is fake
    assert container.resolve(Database) is real
    with container.override(Repository, Repository(fake)):
        assert container.resolve(Repository).db is fake
    with pytest.raises(errors.ConfigurationError, match="nothing registered for Repository"):
        container.resolve(Repository)


def test_container_detects_cycles() -> None:
    container = Container()
    container.register(Database, lambda c: c.resolve(Repository))  # type: ignore[arg-type, return-value]
    container.register(Repository, lambda c: Repository(c.resolve(Database)))
    with pytest.raises(
        errors.ConfigurationError, match="circular dependency: Repository -> Database -> Repository"
    ):
        container.resolve(Repository)


# --- typing ---------------------------------------------------------------------------


def test_json_alias_accepts_nested_json() -> None:
    document: JSONObject = {"a": [1, 2.5, "x", None, {"b": True}]}
    assert json.loads(json.dumps(document)) == document
