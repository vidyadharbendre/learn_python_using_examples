"""
Lesson 6 — Observability in Practice: An Instrumented Checkout, and Debugging With It
======================================================================================

Module 11_observability · Lesson 6 of 6 · Previous: health_and_slos.py · Next module: 12_clean_architecture

This lesson instruments a small checkout service with all three signals at once, using
one wrapper that every request passes through (like the middleware in 08 lesson 4)::

    request ─► observed():  bind request_id ─► root span ─► handler ─► log + metrics
                               (logs)           (traces)      │         (RED, SLO)
                                                              ├─ span: reserve_stock
                                                              └─ span: charge_payment

Then it does what observability is *for*: an on-call engineer investigates. Metrics say
something is wrong, **logs** for the failing requests carry a ``trace_id``, and that
trace shows exactly which downstream call failed and how long everything took.

What you will learn
-------------------
- **One instrumentation point** for every request, so no handler can forget to log,
  measure, or trace.
- **Correlation**: a structlog processor copies the current ``trace_id``/``span_id`` into
  every log line, which joins logs and traces.
- Deriving the RED summary and **SLO** status (availability, p95 latency) from the
  metrics the wrapper recorded.
- The debugging workflow: **metrics -> logs -> trace**.
- Keeping observability code out of business code: the handler only knows about spans
  for its own steps, nothing about counters or log formats.

Key concepts
------------
instrumentation · middleware · correlation IDs · golden signals / RED · SLO evaluation ·
"metrics tell you that, traces tell you where, logs tell you why"

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–5 (each part here is explained there in full).
- structlog (a project dependency). Everything else is standard library.

How to run
----------
::

    python src/lpe/modules/11_observability/src/observability_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k observability_in_practice

Try it yourself
---------------
1. Add a ``route`` label and a second endpoint (``/refund``). Can you still compute the
   checkout SLO on its own?
2. Make 1% of requests slow (2 s) instead of failing. Which signal shows it first, and
   how do you find one of the slow requests' traces?
3. Sample traces: keep every trace that has an error or takes over 500 ms, and only 5%
   of the rest ("tail-based sampling"). How many traces does the demo keep now?

Further reading
---------------
- OpenTelemetry, logs and trace correlation: https://opentelemetry.io/docs/concepts/signals/logs/
- Google SRE book, "Monitoring Distributed Systems" (the four golden signals):
  https://sre.google/sre-book/monitoring-distributed-systems/
- Charity Majors, Liz Fong-Jones, George Miranda: *Observability Engineering* (O'Reilly, 2022)
- structlog + OpenTelemetry: https://www.structlog.org/en/stable/frameworks.html
"""

from __future__ import annotations

import bisect
import io
import json
import random
import uuid
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, TextIO

import structlog
from structlog.contextvars import bound_contextvars, merge_contextvars
from structlog.typing import EventDict, FilteringBoundLogger, WrappedLogger

# ======================================================================================
# Time: a fake clock makes every duration (and so every output line) deterministic
# ======================================================================================


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_796_000_000.0

    def __call__(self) -> float:
        return self.now

    def work(self, seconds: float) -> None:
        self.now += seconds


# ======================================================================================
# Traces (lesson 4, condensed)
# ======================================================================================


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_id: str | None
    start: float
    end: float = 0.0
    status: str = "ok"
    error: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        return (self.end - self.start) * 1000


_current: ContextVar[Span | None] = ContextVar("current_span", default=None)


@dataclass
class Tracer:
    clock: Callable[[], float]
    rng: random.Random
    finished: list[Span] = field(default_factory=list)

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Generator[Span, None, None]:
        parent = _current.get()
        span = Span(
            name,
            trace_id=parent.trace_id if parent else f"{self.rng.getrandbits(128):032x}",
            span_id=f"{self.rng.getrandbits(64):016x}",
            parent_id=parent.span_id if parent else None,
            start=self.clock(),
            attributes=attributes,
        )
        token = _current.set(span)
        try:
            yield span
        except Exception as err:
            span.status, span.error = "error", f"{type(err).__name__}: {err}"
            raise
        finally:
            span.end = self.clock()
            _current.reset(token)
            self.finished.append(span)

    def trace(self, trace_id: str) -> list[Span]:
        """The trace's spans in tree order: each parent before its children. (Sorting by
        start time alone is ambiguous: a child can start at the same instant as its parent.)"""
        spans = [s for s in self.finished if s.trace_id == trace_id]
        children: dict[str | None, list[Span]] = {}
        for span in spans:
            children.setdefault(span.parent_id, []).append(span)
        ids = {s.span_id for s in spans}
        ordered: list[Span] = []

        def visit(span: Span) -> None:
            ordered.append(span)
            for child in sorted(children.get(span.span_id, []), key=lambda c: c.start):
                visit(child)

        for root in sorted((s for s in spans if s.parent_id not in ids), key=lambda s: s.start):
            visit(root)
        return ordered


def waterfall(spans: list[Span]) -> list[str]:
    """Walk the tree from the root. (Sorting by start time alone isn't enough: a child can
    start at the same instant as its parent.)"""
    children: dict[str | None, list[Span]] = {}
    for span in spans:
        children.setdefault(span.parent_id, []).append(span)
    ids = {s.span_id for s in spans}
    lines: list[str] = []

    def walk(span: Span, depth: int) -> None:
        flag = f"  <-- {span.error}" if span.status == "error" else ""
        lines.append(
            f"{'  ' * depth}{span.name:<{24 - 2 * depth}} {span.duration_ms:6.0f} ms{flag}"
        )
        for child in sorted(children.get(span.span_id, []), key=lambda c: c.start):
            walk(child, depth + 1)

    for root in (s for s in spans if s.parent_id not in ids):
        walk(root, 0)
    return lines


# ======================================================================================
# Logs (lesson 2, condensed) with trace correlation
# ======================================================================================


def add_trace_ids(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
    """The join between logs and traces: every line says which trace it belongs to."""
    span = _current.get()
    if span is not None:
        event["trace_id"], event["span_id"] = span.trace_id, span.span_id
    return event


def make_logger(stream: TextIO) -> FilteringBoundLogger:
    logger: FilteringBoundLogger = structlog.wrap_logger(
        structlog.PrintLogger(file=stream),
        processors=[
            merge_contextvars,
            add_trace_ids,
            structlog.processors.add_log_level,
            structlog.processors.JSONRenderer(sort_keys=True),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(20),  # INFO
    )
    return logger


# ======================================================================================
# Metrics (lesson 3, condensed)
# ======================================================================================

BUCKETS_MS = (50, 100, 250, 500, 1000, 2500)


@dataclass
class Metrics:
    requests: Counter[tuple[str, int]] = field(default_factory=Counter)  # (route, status) -> count
    latency_counts: dict[str, list[int]] = field(default_factory=dict)  # route -> per-bucket counts
    dependency_errors: Counter[str] = field(default_factory=Counter)

    def record(self, route: str, status: int, duration_ms: float) -> None:
        self.requests[(route, status)] += 1
        counts = self.latency_counts.setdefault(route, [0] * (len(BUCKETS_MS) + 1))
        counts[bisect.bisect_left(BUCKETS_MS, duration_ms)] += 1

    def total(self, route: str) -> int:
        return sum(n for (r, _), n in self.requests.items() if r == route)

    def errors(self, route: str) -> int:
        return sum(n for (r, status), n in self.requests.items() if r == route and status >= 500)

    def fraction_under(self, route: str, threshold_ms: int) -> float:
        """Share of requests at or under a bucket boundary (exact for boundaries)."""
        counts = self.latency_counts.get(route, [])
        index = BUCKETS_MS.index(threshold_ms)
        return sum(counts[: index + 1]) / sum(counts) if counts else 1.0

    def render(self) -> str:
        lines = ["# TYPE checkout_requests_total counter"]
        lines += [
            f'checkout_requests_total{{route="{r}",status="{s}"}} {n}'
            for (r, s), n in sorted(self.requests.items())
        ]
        lines.append("# TYPE dependency_errors_total counter")
        lines += [
            f'dependency_errors_total{{dependency="{d}"}} {n}'
            for d, n in sorted(self.dependency_errors.items())
        ]
        return "\n".join(lines)


# ======================================================================================
# The one instrumentation point every request passes through
# ======================================================================================


class DependencyError(Exception):
    def __init__(self, dependency: str, message: str) -> None:
        super().__init__(message)
        self.dependency = dependency


@dataclass
class Observability:
    clock: FakeClock
    log: FilteringBoundLogger
    tracer: Tracer
    metrics: Metrics = field(default_factory=Metrics)

    def observed(
        self,
        route: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        request: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        request_id = (
            request.get("request_id") or uuid.UUID(int=self.tracer.rng.getrandbits(128)).hex[:12]
        )
        start = self.clock()
        with bound_contextvars(request_id=request_id, route=route), self.tracer.span(route) as root:
            self.log.info("request_started")
            try:
                body = handler(request)
                status = 200
            except DependencyError as err:  # a downstream failure: our fault from the user's view
                self.metrics.dependency_errors[err.dependency] += 1
                self.log.error("request_failed", dependency=err.dependency, error=str(err))
                status, body = 502, {"error": "a dependency failed", "request_id": request_id}
                root.status, root.error = "error", f"{err.dependency}: {err}"
            duration_ms = (self.clock() - start) * 1000
            self.metrics.record(route, status, duration_ms)
            self.log.info("request_finished", status=status, duration_ms=round(duration_ms, 1))
        return status, body


# ======================================================================================
# The business code: knows about its own steps, nothing about log formats or counters
# ======================================================================================


@dataclass
class CheckoutService:
    clock: FakeClock
    tracer: Tracer
    rng: random.Random
    payment_failure_rate: float = 0.02

    def reserve_stock(self, sku: str) -> None:
        with self.tracer.span("inventory.reserve", sku=sku):
            self.clock.work(self.rng.uniform(0.010, 0.030))

    def charge(self, amount_cents: int) -> str:
        with self.tracer.span("payment.charge", amount_cents=amount_cents):
            self.clock.work(self.rng.uniform(0.060, 0.120))
            if self.rng.random() < self.payment_failure_rate:
                self.clock.work(0.500)  # the provider times out slowly before failing
                raise DependencyError("payment", "provider returned 503")
            return f"pay_{self.rng.getrandbits(32):08x}"

    def checkout(self, request: dict[str, Any]) -> dict[str, Any]:
        self.reserve_stock(request["sku"])
        payment_id = self.charge(request["amount_cents"])
        return {"status": "confirmed", "payment_id": payment_id}


def build(
    stream: TextIO, seed: int = 11, payment_failure_rate: float = 0.02
) -> tuple[Observability, CheckoutService]:
    clock = FakeClock()
    rng = random.Random(seed)
    tracer = Tracer(clock, rng)
    obs = Observability(clock, make_logger(stream), tracer)
    return obs, CheckoutService(clock, tracer, rng, payment_failure_rate)


def slo_report(metrics: Metrics, route: str = "/checkout") -> dict[str, Any]:
    total, errors = metrics.total(route), metrics.errors(route)
    availability = 1 - errors / total if total else 1.0
    fast = metrics.fraction_under(route, 250)
    return {
        "requests": total,
        "availability": round(availability, 4),
        "availability_slo_met": availability >= 0.99,
        "under_250ms": round(fast, 4),
        "latency_slo_met": fast >= 0.95,
    }


def main() -> None:
    stream = io.StringIO()
    obs, service = build(stream)
    for i in range(300):
        obs.observed("/checkout", service.checkout, {"sku": "MUG-1", "amount_cents": 850 + i})

    print("— 1. metrics: is something wrong? —")
    report = slo_report(obs.metrics)
    print("  ", report)
    print("  ", obs.metrics.render().replace("\n", "\n   "))

    print("\n— 2. logs: which requests failed, and why? —")
    events = [json.loads(line) for line in stream.getvalue().splitlines()]
    failures = [e for e in events if e["event"] == "request_failed"]
    print(f"   {len(events)} log lines; {len(failures)} request_failed. The first one:")
    print("  ", json.dumps(failures[0], sort_keys=True))

    print("\n— 3. trace: where did it fail, and how long did each step take? —")
    for line in waterfall(obs.tracer.trace(failures[0]["trace_id"])):
        print("  ", line)

    every_line = [e for e in events if e.get("request_id") == failures[0]["request_id"]]
    print(
        f"\n   all {len(every_line)} log lines of that request share trace_id: {len({e['trace_id'] for e in every_line}) == 1}"
    )


if __name__ == "__main__":
    main()
