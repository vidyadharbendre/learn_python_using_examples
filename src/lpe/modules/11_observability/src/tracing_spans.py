"""
Lesson 4 — Tracing: Spans, Context Propagation, and Distributed Traces
======================================================================

Module 11_observability · Lesson 4 of 6 · Previous: metrics_and_instrumentation.py · Next: health_and_slos.py

A metric says "p99 checkout latency is 900 ms". A log says "checkout finished". Neither
says **where the 900 ms went**. A **trace** does: it records one request as a tree of
timed **spans** (operations), even when the request crosses several services::

    checkout                     [========================================] 420 ms
      reserve_stock              [====]                                     40 ms
      charge_payment                   [==============================]    320 ms
        bank.authorize (another service) [========================]        280 ms  <- here!
      send_confirmation                                              [==]   30 ms

This lesson builds a minimal tracer with the same concepts and the same header format
as **OpenTelemetry**, the industry standard, so its real API will feel familiar.

What you will learn
-------------------
- A **span**: name, start/end time, attributes (``order_id``), status (ok/error), and
  IDs: a ``trace_id`` shared by the whole request and a ``span_id`` per operation, with a
  ``parent_id`` linking each span to its parent.
- ``with tracer.span("name"):`` as a context manager; a ``ContextVar`` holds the *current*
  span, so nesting works automatically (and across ``await``, per task).
- Exceptions mark the span as an error, record the exception, and still re-raise.
- **Propagation** between services: ``inject`` writes the W3C ``traceparent`` header
  (``00-<trace_id>-<span_id>-01``); the receiving service ``extract``\\s it and continues
  the same trace.
- Rendering a trace as a text **waterfall**, and finding the slowest span.
- **Correlation**: putting the ``trace_id`` into log lines (lesson 2) so you can jump
  from a log line to its trace.

Key concepts
------------
distributed tracing · trace · span · trace ID / span ID · parent span · attributes ·
span status · context propagation · traceparent (W3C Trace Context) · waterfall ·
critical path

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3. 06_asyncio_concurrency (TaskGroup).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/11_observability/src/tracing_spans.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k tracing_spans

Try it yourself
---------------
1. Add **sampling**: keep only 10% of traces (decide once, at the root span, and carry
   the decision in the ``traceparent`` flags). Why must child spans follow the root's
   decision?
2. Add ``span.add_event("cache_miss", key=...)`` and show events in the waterfall.
3. Install ``opentelemetry-sdk`` and rewrite ``checkout`` with its tracer and a
   ``ConsoleSpanExporter``. Which of this lesson's names map to which of theirs?

Further reading
---------------
- OpenTelemetry, "Traces" concepts: https://opentelemetry.io/docs/concepts/signals/traces/
- W3C Trace Context (the traceparent header): https://www.w3.org/TR/trace-context/
- OpenTelemetry Python: https://opentelemetry.io/docs/languages/python/
- Google's Dapper paper (where modern tracing comes from):
  https://research.google/pubs/dapper-a-large-scale-distributed-systems-tracing-infrastructure/
"""

from __future__ import annotations

import asyncio
import functools
import random
import re
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")
Clock = Callable[[], float]

# ======================================================================================
# Spans and the tracer
# ======================================================================================


@dataclass(frozen=True)
class SpanContext:
    """What crosses process boundaries: just the IDs."""

    trace_id: str  # 32 hex characters
    span_id: str  # 16 hex characters


@dataclass
class Span:
    name: str
    context: SpanContext
    parent_id: str | None
    service: str
    start: float
    end: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    status: Literal["ok", "error"] = "ok"
    error: str | None = None

    @property
    def duration(self) -> float:
        return (self.end or self.start) - self.start

    def set(self, **attributes: Any) -> None:
        self.attributes.update(attributes)


_current_span: ContextVar[Span | None] = ContextVar("current_span", default=None)


def current_span() -> Span | None:
    return _current_span.get()


@dataclass
class InMemoryExporter:
    """Real tracers send finished spans to a backend (Jaeger, Tempo, Honeycomb, ...)."""

    spans: list[Span] = field(default_factory=list)

    def export(self, span: Span) -> None:
        self.spans.append(span)

    def trace(self, trace_id: str) -> list[Span]:
        return sorted(
            (s for s in self.spans if s.context.trace_id == trace_id), key=lambda s: s.start
        )


class Tracer:
    def __init__(
        self,
        service: str,
        exporter: InMemoryExporter,
        clock: Clock = time.perf_counter,
        rng: random.Random | None = None,
    ) -> None:
        self.service = service
        self.exporter = exporter
        self._clock = clock
        self._rng = rng or random.Random()

    def _new_id(self, hex_chars: int) -> str:
        return f"{self._rng.getrandbits(hex_chars * 4):0{hex_chars}x}"

    @contextmanager
    def span(
        self, name: str, parent: SpanContext | None = None, **attributes: Any
    ) -> Generator[Span, None, None]:
        """Start a span as a child of ``parent`` (from another service) or of the current span."""
        local_parent = current_span()
        parent_ctx = parent or (local_parent.context if local_parent else None)
        trace_id = parent_ctx.trace_id if parent_ctx else self._new_id(32)  # no parent: a new trace
        span = Span(
            name=name,
            context=SpanContext(trace_id, self._new_id(16)),
            parent_id=parent_ctx.span_id if parent_ctx else None,
            service=self.service,
            start=self._clock(),
            attributes=dict(attributes),
        )
        token = _current_span.set(span)  # children started inside will see this span
        try:
            yield span
        except Exception as err:
            span.status, span.error = "error", f"{type(err).__name__}: {err}"
            raise  # tracing must never swallow errors
        finally:
            span.end = self._clock()
            _current_span.reset(token)
            self.exporter.export(span)

    def traced(self, name: str | None = None) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """``@tracer.traced()``: a span around every call of the function."""

        def decorator(func: Callable[P, R]) -> Callable[P, R]:
            @functools.wraps(func)
            def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                with self.span(name or func.__name__):
                    return func(*args, **kwargs)

            return wrapper

        return decorator


# ======================================================================================
# Propagation: the W3C traceparent header
# ======================================================================================

TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def inject(headers: dict[str, str]) -> dict[str, str]:
    """Add the current span's context to outgoing request headers."""
    span = current_span()
    if span is not None:
        headers["traceparent"] = f"00-{span.context.trace_id}-{span.context.span_id}-01"
    return headers


def extract(headers: dict[str, str]) -> SpanContext | None:
    """Read the caller's context from incoming headers. Malformed headers are ignored:
    a bad header must never break the request, only start a fresh trace."""
    match = TRACEPARENT.match(headers.get("traceparent", ""))
    return SpanContext(match.group(1), match.group(2)) if match else None


# ======================================================================================
# Viewing a trace
# ======================================================================================


def waterfall(spans: list[Span], width: int = 40) -> list[str]:
    if not spans:
        return []
    by_parent: dict[str | None, list[Span]] = {}
    for span in spans:
        by_parent.setdefault(span.parent_id, []).append(span)
    ids = {s.context.span_id for s in spans}
    roots = [s for s in spans if s.parent_id not in ids]
    t0 = min(s.start for s in spans)
    total = max((s.end or s.start) for s in spans) - t0 or 1.0
    lines: list[str] = []

    def walk(span: Span, depth: int) -> None:
        offset = round((span.start - t0) / total * width)
        length = max(1, round(span.duration / total * width))
        bar = " " * offset + "=" * length
        flag = " ERROR" if span.status == "error" else ""
        label = f"{'  ' * depth}{span.name} ({span.service})"
        lines.append(f"{label:38} [{bar:<{width}}] {span.duration * 1000:4.0f} ms{flag}")
        for child in sorted(by_parent.get(span.context.span_id, []), key=lambda s: s.start):
            walk(child, depth + 1)

    for root in roots:
        walk(root, 0)
    return lines


def slowest_leaf(spans: list[Span]) -> Span:
    """The span with no children that took longest: usually where to look first."""
    parents = {s.parent_id for s in spans}
    return max((s for s in spans if s.context.span_id not in parents), key=lambda s: s.duration)


# ======================================================================================
# Demo: two "services" sharing one exporter, a fake clock to make timings exact
# ======================================================================================


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def work(self, seconds: float) -> None:
        self.now += seconds


def build_demo(clock: FakeClock, exporter: InMemoryExporter) -> tuple[Tracer, Callable[..., str]]:
    shop = Tracer("shop", exporter, clock, random.Random(1))
    bank = Tracer("bank", exporter, clock, random.Random(2))

    def bank_authorize(headers: dict[str, str], amount_cents: int, decline: bool) -> str:
        """Runs in the bank's service: it continues the trace from the incoming header."""
        with bank.span("bank.authorize", parent=extract(headers), amount_cents=amount_cents):
            clock.work(0.280)
            if decline:
                raise PermissionError("card declined")
            return "auth_123"

    @shop.traced()
    def reserve_stock() -> None:
        clock.work(0.040)

    def charge_payment(amount_cents: int, decline: bool) -> str:
        with shop.span("charge_payment", amount_cents=amount_cents):
            clock.work(0.020)
            outgoing = inject({"content-type": "application/json"})  # an HTTP call to the bank
            result = bank_authorize(outgoing, amount_cents, decline)
            clock.work(0.020)
            return result

    def checkout(order_id: str, decline: bool = False) -> str:
        with shop.span("checkout", order_id=order_id) as root:
            reserve_stock()
            clock.work(0.010)
            charge_payment(850, decline)
            with shop.span("send_confirmation"):
                clock.work(0.030)
            return root.context.trace_id

    return shop, checkout


async def async_children(tracer: Tracer) -> list[tuple[str, str | None]]:
    """Spans started in TaskGroup tasks get the right parent: each task copies the context."""
    with tracer.span("fan_out") as parent:

        async def child(name: str) -> None:
            with tracer.span(name):
                await asyncio.sleep(0)

        async with asyncio.TaskGroup() as tg:
            for name in ("fetch_a", "fetch_b", "fetch_c"):
                tg.create_task(child(name))
    spans = tracer.exporter.trace(parent.context.trace_id)
    return [
        (s.name, "fan_out" if s.parent_id == parent.context.span_id else s.parent_id) for s in spans
    ]


def main() -> None:
    clock, exporter = FakeClock(), InMemoryExporter()
    _, checkout = build_demo(clock, exporter)

    trace_id = checkout("A-1")
    spans = exporter.trace(trace_id)
    print(f"trace {trace_id} ({len(spans)} spans, 2 services):")
    for line in waterfall(spans):
        print("  ", line)
    slow = slowest_leaf(spans)
    print(f"slowest leaf: {slow.name} in {slow.service}, {slow.duration * 1000:.0f} ms")

    print("\na declined payment:")
    with suppress(PermissionError):  # the error is still recorded on the spans
        checkout("A-2", decline=True)
    failed = exporter.trace(exporter.spans[-1].context.trace_id)
    for line in waterfall(failed):
        print("  ", line)
    print("errors:", [(s.name, s.error) for s in failed if s.status == "error"])

    print("\npropagation header:", inject({}) or "(none outside a span)")
    print("malformed header ->", extract({"traceparent": "garbage"}))

    print(
        "\nasync children:",
        asyncio.run(async_children(Tracer("worker", InMemoryExporter(), rng=random.Random(3)))),
    )


if __name__ == "__main__":
    main()
