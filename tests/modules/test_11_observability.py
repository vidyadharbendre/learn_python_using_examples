"""Tests for module 11_observability.

Observability code is tested like any other code, with one twist: the *output* is the
product. These tests parse JSON log lines, read metric values and the exposition text,
and walk recorded spans, so a broken log field or a missing trace ID fails a test.

Time is faked everywhere (latencies, timestamps, SLO windows), so results are exact.

Run all:        python -m pytest tests/modules/test_11_observability.py
Run one lesson: python -m pytest tests/modules/test_11_observability.py -k tracing_spans
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import logging
import math
import random
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "modules" / "11_observability" / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"obs_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # @dataclass needs this
    spec.loader.exec_module(module)
    return module


basic = load_lesson("logging_fundamentals")
structured = load_lesson("structured_logging")
metrics = load_lesson("metrics_and_instrumentation")
tracing = load_lesson("tracing_spans")
health = load_lesson("health_and_slos")
practice = load_lesson("observability_in_practice")


Decorator = Callable[[Callable[..., Any]], Callable[..., Any]]


def fixed_clock() -> float:
    return 1_796_000_000.0


# --- 1. logging fundamentals ----------------------------------------------------------


@pytest.fixture
def configured() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    basic.configure(stream, level="INFO")
    yield stream
    basic.reset_logging()  # otherwise propagate=False would hide shop.* records from caplog


def test_logging_fundamentals_levels_and_messages(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="shop"):
        basic.checkout("A-1", "ok")
        basic.checkout("A-2", "expired")
    records = [(r.name, r.levelname, r.getMessage()) for r in caplog.records]
    assert ("shop.payments", "DEBUG", "charging order=A-1 amount_cents=850") in records
    assert ("shop.payments", "INFO", "payment captured order=A-1 amount_cents=850") in records
    assert ("shop.payments", "WARNING", "card expired for order=A-2") in records


def test_logging_fundamentals_exception_includes_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR, logger="shop"):
        assert basic.checkout("A-3", "bank-down") is None
    [record] = caplog.records
    assert record.levelname == "ERROR"
    assert record.exc_info is not None and record.exc_info[0] is ConnectionError
    assert "Traceback" in caplog.text


def test_logging_fundamentals_lazy_formatting_keeps_arguments(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="shop"):
        basic.reserve("MUG-1", 2)
    [record] = caplog.records
    assert record.msg == "reserved sku=%s quantity=%d"  # the template...
    assert record.args == ("MUG-1", 2)  # ...and the values, kept separately


def test_logging_fundamentals_config_filters_by_level(configured: io.StringIO) -> None:
    basic.checkout("A-1", "ok")
    output = configured.getvalue()
    assert "payment captured" in output
    assert "charging" not in output  # DEBUG is below the configured INFO


def test_logging_fundamentals_hierarchy_and_library_setup() -> None:
    # A parent only links up once it exists: until someone calls getLogger("shop"),
    # shop.payments' parent is the root logger. Creating "shop" re-links its children.
    logging.getLogger("shop")
    assert basic.payments_log.parent is not None and basic.payments_log.parent.name == "shop"
    # (No check for the library's NullHandler here: an application's dictConfig resets the
    # handlers of child loggers like shop.payments, so it depends on which tests ran first.)


def test_logging_fundamentals_reset_restores_propagation(configured: io.StringIO) -> None:
    shop = logging.getLogger("shop")
    assert shop.propagate is False and shop.handlers
    basic.reset_logging()
    assert shop.propagate is True and shop.handlers == []


# --- 2. structured logging ------------------------------------------------------------


def json_events(stream: io.StringIO) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = structured.parse_json_lines(stream.getvalue())
    return events


@pytest.fixture
def log_stream() -> tuple[Any, io.StringIO]:
    stream = io.StringIO()
    return structured.make_logger(stream, "json", clock=fixed_clock), stream


def test_structured_logging_events_are_json_with_standard_fields(
    log_stream: tuple[Any, io.StringIO],
) -> None:
    log, stream = log_stream
    log.info("payment_captured", order_id="A-1", amount_cents=850)
    [event] = json_events(stream)
    assert event == {
        "event": "payment_captured",
        "order_id": "A-1",
        "amount_cents": 850,
        "level": "info",
        "timestamp": "2026-11-30T00:53:20.000Z",
    }


def test_structured_logging_bind_and_context_reach_every_line(
    log_stream: tuple[Any, io.StringIO],
) -> None:
    log, stream = log_stream
    structured.handle_request(
        log, "req-1", 42, "A-1", {"status": "ok", "card_number": "4111111111111111"}
    )
    events = json_events(stream)
    assert [e["event"] for e in events] == [
        "request_started",
        "stock_reserved",
        "payment_captured",
        "request_finished",
    ]
    assert all(e["request_id"] == "req-1" and e["user_id"] == 42 for e in events)
    assert (
        next(e for e in events if e["event"] == "payment_captured")["order_id"] == "A-1"
    )  # from bind()
    assert "order_id" not in next(
        e for e in events if e["event"] == "stock_reserved"
    )  # bind() is local


def test_structured_logging_context_is_cleared_after_the_request(
    log_stream: tuple[Any, io.StringIO],
) -> None:
    log, stream = log_stream
    structured.handle_request(log, "req-1", 42, "A-1", {"status": "ok"})
    log.info("after_request")
    assert "request_id" not in json_events(stream)[-1]


def test_structured_logging_redacts_secrets_at_any_depth(
    log_stream: tuple[Any, io.StringIO],
) -> None:
    log, stream = log_stream
    log.info(
        "login",
        password="hunter2",  # pragma: allowlist secret
        headers={"Authorization": "Bearer abc", "Accept": "json"},
        cards=[{"card_number": "4111", "cvv": "123"}],
    )
    [event] = json_events(stream)
    assert event["password"] == "***"
    assert event["headers"] == {"Authorization": "***", "Accept": "json"}
    assert event["cards"] == [{"card_number": "***", "cvv": "***"}]
    assert "hunter2" not in stream.getvalue() and "4111" not in stream.getvalue()


def test_structured_logging_level_filtering() -> None:
    stream = io.StringIO()
    log = structured.make_logger(stream, level=logging.WARNING, clock=fixed_clock)
    log.info("ignored")
    log.warning("kept")
    assert [e["event"] for e in json_events(stream)] == ["kept"]


def test_structured_logging_exceptions_are_rendered(log_stream: tuple[Any, io.StringIO]) -> None:
    log, stream = log_stream
    try:
        raise ValueError("bad input")
    except ValueError:
        log.error("failed", exc_info=True)
    [event] = json_events(stream)
    assert "ValueError: bad input" in event["exception"]


def test_structured_logging_console_renderer_is_human_readable() -> None:
    stream = io.StringIO()
    structured.make_logger(stream, "console", clock=fixed_clock).info(
        "payment_captured", order_id="A-1"
    )
    line = stream.getvalue()
    assert "payment_captured" in line and "order_id=A-1" in line and not line.startswith("{")


async def test_structured_logging_concurrent_tasks_keep_their_own_context() -> None:
    stream = io.StringIO()
    await structured.handle_concurrently(structured.make_logger(stream, clock=fixed_clock))
    events = json_events(stream)
    assert sorted((e["request_id"], e["n"]) for e in events) == [
        ("req-A", 1),
        ("req-A", 2),
        ("req-B", 1),
        ("req-B", 2),
    ]


# --- 3. metrics and instrumentation ---------------------------------------------------


def test_metrics_and_instrumentation_counter() -> None:
    c = metrics.Counter("x_total", "x", ["outcome"])
    c.inc(outcome="ok")
    c.inc(2, outcome="ok")
    c.inc(outcome="error")
    assert (c.value(outcome="ok"), c.value(outcome="error"), c.value(outcome="never")) == (3, 1, 0)
    with pytest.raises(ValueError, match="only go up"):
        c.inc(-1, outcome="ok")
    with pytest.raises(ValueError, match="needs labels"):
        c.inc(status="ok")


def test_metrics_and_instrumentation_gauge() -> None:
    g = metrics.Gauge("queue_depth", "depth")
    g.inc(5)
    g.dec(2)
    assert g.value() == 3
    g.set(10)
    assert g.value() == 10


def test_metrics_and_instrumentation_histogram_buckets_and_quantiles() -> None:
    h = metrics.Histogram("latency_seconds", "latency", buckets=(1, 2, 4))
    for value in (0.5, 1.5, 1.5, 3.0):
        h.observe(value)
    assert h.count() == 4
    assert h.mean() == pytest.approx(1.625)
    assert h.quantile(0.5) == pytest.approx(1.5)  # interpolated inside the (1, 2] bucket
    assert h.quantile(1.0) == pytest.approx(4.0)
    assert h.quantile(0.0) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        h.quantile(1.5)
    assert math.isnan(metrics.Histogram("empty", "e", buckets=(1,)).quantile(0.5))


def test_metrics_and_instrumentation_histogram_rejects_bad_buckets() -> None:
    for buckets in ((2, 1), (1, 1, 2)):
        with pytest.raises(ValueError, match="increasing"):
            metrics.Histogram("h", "h", buckets=buckets)


def test_metrics_and_instrumentation_exposition_format() -> None:
    registry = metrics.Registry()
    registry.counter("req_total", "Requests.", ["code"]).inc(code="200")
    h = registry.histogram("dur_seconds", "Duration.", buckets=(0.1, 1.0))
    h.observe(0.05)
    h.observe(0.5)
    h.observe(5.0)
    lines = registry.render().splitlines()
    assert lines[:3] == [
        "# HELP req_total Requests.",
        "# TYPE req_total counter",
        'req_total{code="200"} 1',
    ]
    assert 'dur_seconds_bucket{le="0.1"} 1' in lines
    assert 'dur_seconds_bucket{le="1"} 2' in lines  # cumulative
    assert 'dur_seconds_bucket{le="+Inf"} 3' in lines
    assert "dur_seconds_count 3" in lines and "dur_seconds_sum 5.55" in lines
    with pytest.raises(ValueError, match="already registered"):
        registry.counter("req_total", "again")


def test_metrics_and_instrumentation_cardinality_guard() -> None:
    c = metrics.Counter("logins_total", "logins", ["user_id"], max_series=3)
    for user in ("a", "b", "c", "a"):
        c.inc(user_id=user)  # existing series are always fine
    with pytest.raises(metrics.CardinalityError):
        c.inc(user_id="d")


def test_metrics_and_instrumentation_instrument_records_red() -> None:
    registry = metrics.Registry()
    requests = registry.counter("r_total", "r", ["operation", "outcome"])
    duration = registry.histogram("d_seconds", "d", ["operation"], buckets=(0.1, 1.0))
    in_flight = registry.gauge("in_flight", "i", ["operation"])
    clock = metrics.FakeClock()
    seen_in_flight: list[float] = []

    instrument: Callable[..., Decorator] = (
        metrics.instrument
    )  # typed for mypy (lesson is path-loaded)

    @instrument(requests, duration, in_flight, "op", clock=clock)
    def work(seconds: float, fail: bool = False) -> str:
        seen_in_flight.append(in_flight.value(operation="op"))
        clock.now += seconds
        if fail:
            raise RuntimeError("boom")
        return "done"

    assert work(0.05) == "done"
    with pytest.raises(RuntimeError):
        work(0.5, fail=True)
    assert requests.value(operation="op", outcome="ok") == 1
    assert requests.value(operation="op", outcome="error") == 1
    assert duration.count(operation="op") == 2
    assert duration.mean(operation="op") == pytest.approx(0.275)
    assert seen_in_flight == [1, 1] and in_flight.value(operation="op") == 0
    assert work.__name__ == "work"


# --- 4. tracing spans -----------------------------------------------------------------


@pytest.fixture
def traced_checkout() -> tuple[Any, Any, Any]:
    clock, exporter = tracing.FakeClock(), tracing.InMemoryExporter()
    _, checkout = tracing.build_demo(clock, exporter)
    return clock, exporter, checkout


def test_tracing_spans_form_one_tree_across_two_services(
    traced_checkout: tuple[Any, Any, Any],
) -> None:
    _, exporter, checkout = traced_checkout
    trace_id = checkout("A-1")
    spans = {s.name: s for s in exporter.trace(trace_id)}
    assert set(spans) == {
        "checkout",
        "reserve_stock",
        "charge_payment",
        "bank.authorize",
        "send_confirmation",
    }
    assert spans["checkout"].parent_id is None
    assert spans["reserve_stock"].parent_id == spans["checkout"].context.span_id
    assert (
        spans["bank.authorize"].parent_id == spans["charge_payment"].context.span_id
    )  # via the header
    assert spans["bank.authorize"].service == "bank"
    assert len({s.context.span_id for s in spans.values()}) == 5


def test_tracing_spans_durations_and_slowest_leaf(traced_checkout: tuple[Any, Any, Any]) -> None:
    _, exporter, checkout = traced_checkout
    spans = exporter.trace(checkout("A-1"))
    durations = {s.name: round(s.duration * 1000) for s in spans}
    assert durations == {
        "checkout": 400,
        "reserve_stock": 40,
        "charge_payment": 320,
        "bank.authorize": 280,
        "send_confirmation": 30,
    }
    assert tracing.slowest_leaf(spans).name == "bank.authorize"
    lines = tracing.waterfall(spans)
    assert len(lines) == 5 and lines[0].startswith("checkout (shop)")
    assert lines[3].startswith("    bank.authorize (bank)")  # nested two levels


def test_tracing_spans_errors_are_recorded_and_reraised(
    traced_checkout: tuple[Any, Any, Any],
) -> None:
    _, exporter, checkout = traced_checkout
    with pytest.raises(PermissionError):
        checkout("A-2", decline=True)
    spans = exporter.trace(exporter.spans[-1].context.trace_id)
    assert {s.name: s.status for s in spans} == {
        "checkout": "error",
        "reserve_stock": "ok",
        "charge_payment": "error",
        "bank.authorize": "error",
    }
    assert "ERROR" in "".join(tracing.waterfall(spans))
    assert tracing.current_span() is None  # context restored even after the exception


def test_tracing_spans_traceparent_round_trip() -> None:
    tracer = tracing.Tracer("svc", tracing.InMemoryExporter(), rng=random.Random(5))
    assert tracing.inject({}) == {}
    with tracer.span("outer") as span:
        header = tracing.inject({})["traceparent"]
        assert header == f"00-{span.context.trace_id}-{span.context.span_id}-01"
        assert tracing.extract({"traceparent": header}) == span.context
    for bad in ("", "garbage", "01-" + "0" * 32 + "-" + "0" * 16 + "-01", "00-XYZ-123-01"):
        assert tracing.extract({"traceparent": bad}) is None


def test_tracing_spans_ids_have_w3c_lengths() -> None:
    tracer = tracing.Tracer("svc", tracing.InMemoryExporter(), rng=random.Random(5))
    with tracer.span("s") as span:
        assert len(span.context.trace_id) == 32 and len(span.context.span_id) == 16
        int(span.context.trace_id, 16)  # valid hex


def test_tracing_spans_decorator_and_attributes() -> None:
    exporter = tracing.InMemoryExporter()
    tracer = tracing.Tracer("svc", exporter, rng=random.Random(1))

    traced: Callable[..., Decorator] = tracer.traced

    @traced()
    def load_user(user_id: int) -> int:
        current = tracing.current_span()
        assert current is not None
        current.set(user_id=user_id)
        return user_id

    assert load_user(7) == 7
    [span] = exporter.spans
    assert (span.name, span.attributes) == ("load_user", {"user_id": 7})


async def test_tracing_spans_async_children_have_the_right_parent() -> None:
    tracer = tracing.Tracer("worker", tracing.InMemoryExporter(), rng=random.Random(3))
    pairs = await tracing.async_children(tracer)
    assert pairs[0] == ("fan_out", None)
    assert sorted(pairs[1:]) == [
        ("fetch_a", "fan_out"),
        ("fetch_b", "fan_out"),
        ("fetch_c", "fan_out"),
    ]


# --- 5. health and SLOs ---------------------------------------------------------------


async def ok() -> None:
    return None


async def broken() -> None:
    raise ConnectionError("down")


async def hangs() -> None:
    await asyncio.sleep(10)


@pytest.mark.parametrize(
    ("checks", "status", "http"),
    [
        ([("db", ok, True), ("recs", ok, False)], "ready", 200),
        ([("db", ok, True), ("recs", broken, False)], "degraded", 200),
        ([("db", broken, True), ("recs", ok, False)], "not_ready", 503),
        ([("db", hangs, True)], "not_ready", 503),
    ],
)
async def test_health_and_slos_readiness(
    checks: list[tuple[str, Any, bool]], status: str, http: int
) -> None:
    report = await health.readiness(
        [health.HealthCheck(n, p, critical=c, timeout=0.02) for n, p, c in checks]
    )
    assert (report.status, report.http_status) == (status, http)


async def test_health_and_slos_checks_run_concurrently_with_timeouts() -> None:
    checks = [health.HealthCheck(f"slow{i}", hangs, timeout=0.05) for i in range(5)]
    loop = asyncio.get_running_loop()
    start = loop.time()
    report = await health.readiness(checks)
    assert loop.time() - start < 0.2  # 5 x 0.05 s would be 0.25 s if run one by one
    assert {r.status for r in report.checks} == {"timeout"}


def test_health_and_slos_liveness_ignores_dependencies() -> None:
    assert health.liveness() == {"status": "alive"}


def test_health_and_slos_event_windows() -> None:
    events = health.EventLog()
    for t, good in [(1, True), (2, False), (3, True), (10, False)]:
        events.record(t, good)
    assert events.window(now=10, seconds=100) == (4, 2)
    assert events.window(now=10, seconds=8) == (2, 1)  # events at t=3 and t=10 (window is (2, 10])
    assert events.window(now=2, seconds=1) == (1, 1)
    assert events.window(now=0.5, seconds=1) == (0, 0)


def test_health_and_slos_error_budget_arithmetic() -> None:
    slo = health.SLO("x", target=0.99)
    events = health.EventLog()
    for i in range(1000):
        events.record(i + 1, good=i % 200 != 0)  # t = 1..1000; 5 bad out of 1000 = 0.5%
    status = health.budget(slo, events, now=1000)
    assert (status.total, status.bad) == (1000, 5)
    assert status.sli == pytest.approx(0.995)
    assert status.budget_allowed == pytest.approx(10)  # 1% of 1000
    assert status.budget_used == pytest.approx(0.5) and status.budget_remaining == pytest.approx(
        0.5
    )
    assert health.burn_rate(slo, events, now=1000, seconds=1000) == pytest.approx(0.5)


def test_health_and_slos_page_fires_during_and_stops_after_an_incident() -> None:
    slo, rule = health.SLO("checkout", 0.999), health.PAGE_FAST_BURN
    events = health.EventLog()
    health.simulate(events, 0, 2 * health.DAY, per_minute=100, error_every=5000)
    start = 2 * health.DAY
    health.simulate(
        events, start, start + 20 * health.MINUTE, per_minute=100, error_every=5
    )  # 20% errors
    health.simulate(
        events, start + 20 * health.MINUTE, start + health.HOUR, per_minute=100, error_every=5000
    )

    def at(minutes: float) -> bool:
        return bool(health.firing(rule, slo, events, start + minutes * health.MINUTE))

    assert not at(-10)  # quiet before
    assert not at(2)  # long window not convinced yet
    assert at(5) and at(15)  # both windows burning
    assert not at(30)  # fixed: the short window recovered, so the page stops


def test_health_and_slos_brief_blip_does_not_page() -> None:
    slo, rule = health.SLO("checkout", 0.999), health.PAGE_FAST_BURN
    events = health.EventLog()
    health.simulate(events, 0, health.HOUR, per_minute=100, error_every=5000)
    health.simulate(
        events, health.HOUR, health.HOUR + 60, per_minute=100, error_every=2
    )  # 1 bad minute
    health.simulate(events, health.HOUR + 60, health.HOUR + 120, per_minute=100, error_every=5000)
    assert not health.firing(rule, slo, events, health.HOUR + 120)  # 1h burn too low: no page


# --- 6. observability in practice -----------------------------------------------------


@pytest.fixture
def run() -> tuple[Any, list[dict[str, Any]]]:
    stream = io.StringIO()
    obs, service = practice.build(stream, seed=11, payment_failure_rate=0.05)
    for i in range(200):
        obs.observed("/checkout", service.checkout, {"sku": "MUG-1", "amount_cents": 100 + i})
    return obs, [json.loads(line) for line in stream.getvalue().splitlines()]


def test_observability_in_practice_signals_agree(run: tuple[Any, list[dict[str, Any]]]) -> None:
    obs, events = run
    failed_logs = [e for e in events if e["event"] == "request_failed"]
    failed_roots = [s for s in obs.tracer.finished if s.parent_id is None and s.status == "error"]
    errors = obs.metrics.errors("/checkout")
    assert obs.metrics.total("/checkout") == 200
    assert errors > 0
    assert (
        len(failed_logs) == len(failed_roots) == errors == obs.metrics.dependency_errors["payment"]
    )


def test_observability_in_practice_every_log_line_is_correlated(
    run: tuple[Any, list[dict[str, Any]]],
) -> None:
    _, events = run
    assert all({"request_id", "trace_id", "span_id", "route", "level"} <= set(e) for e in events)
    by_request: dict[str, set[str]] = {}
    for e in events:
        by_request.setdefault(e["request_id"], set()).add(e["trace_id"])
    assert len(by_request) == 200
    assert all(len(trace_ids) == 1 for trace_ids in by_request.values())  # one trace per request


def test_observability_in_practice_log_to_trace_finds_the_failing_step(
    run: tuple[Any, list[dict[str, Any]]],
) -> None:
    obs, events = run
    failure = next(e for e in events if e["event"] == "request_failed")
    spans = obs.tracer.trace(failure["trace_id"])
    assert [s.name for s in spans] == ["/checkout", "inventory.reserve", "payment.charge"]
    assert spans[-1].status == "error" and "503" in spans[-1].error
    assert "<-- DependencyError" in practice.waterfall(spans)[-1]


def test_observability_in_practice_slo_report() -> None:
    stream = io.StringIO()
    obs, service = practice.build(stream, payment_failure_rate=0.0)
    for _ in range(50):
        obs.observed("/checkout", service.checkout, {"sku": "A", "amount_cents": 1})
    report = practice.slo_report(obs.metrics)
    assert report == {
        "requests": 50,
        "availability": 1.0,
        "availability_slo_met": True,
        "under_250ms": 1.0,
        "latency_slo_met": True,
    }
    assert 'checkout_requests_total{route="/checkout",status="200"} 50' in obs.metrics.render()


def test_observability_in_practice_incoming_request_id_is_kept() -> None:
    stream = io.StringIO()
    obs, service = practice.build(stream, payment_failure_rate=0.0)
    obs.observed(
        "/checkout", service.checkout, {"sku": "A", "amount_cents": 1, "request_id": "from-gateway"}
    )
    assert {json.loads(line)["request_id"] for line in stream.getvalue().splitlines()} == {
        "from-gateway"
    }


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize("lesson", [basic, metrics, practice], ids=lambda m: m.__name__)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()


@pytest.mark.parametrize("name", ["structured_logging", "tracing_spans", "health_and_slos"])
def test_lesson_demo_runs_as_script(name: str) -> None:
    """These demos call asyncio.run(), which must not run inside pytest-asyncio's event
    loop management (see 06's test file), so they run as real scripts."""
    completed = subprocess.run(
        [sys.executable, str(LESSONS_DIR / f"{name}.py")],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert completed.stdout.strip()
