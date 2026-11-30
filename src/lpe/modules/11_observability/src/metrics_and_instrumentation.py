"""
Lesson 3 — Metrics: Counters, Gauges, Histograms, and Instrumenting Code
========================================================================

Module 11_observability · Lesson 3 of 6 · Previous: structured_logging.py · Next: tracing_spans.py

Logs tell you *what happened* to one request. **Metrics** tell you *how the whole
system is doing*, cheaply: a few numbers per minute, no matter whether you served ten
requests or ten million. They power dashboards and alerts.

This lesson builds a tiny metrics library with the same three types and the same text
output format as **Prometheus** (the most widely used open-source metrics system), so
you understand what the real ``prometheus_client`` or OpenTelemetry libraries do.

What you will learn
-------------------
- The three core types, and which question each answers:

  =========  ===============================================  ============================
  Type       Answers                                          Example
  =========  ===============================================  ============================
  Counter    "how many, ever?" (only goes up)                 requests, errors, bytes sent
  Gauge      "how many right now?" (up and down)              queue depth, open connections
  Histogram  "how is it distributed?" (counts per bucket)     latency, payload size
  =========  ===============================================  ============================

- **Labels** (``outcome="error"``) to split one metric into series, and the
  **cardinality** trap: a ``user_id`` label creates one series per user and can take
  down a metrics server. A guard refuses runaway label values.
- **Percentiles** (p50, p95, p99) estimated from histogram buckets, and why the
  **average hides** the slow requests your users notice.
- The **RED method** for any service: **R**\\ate, **E**\\rrors, **D**\\uration.
- An ``@instrument`` decorator that records all three for any function.
- Rendering the **Prometheus text exposition format** (what ``/metrics`` endpoints serve).

Key concepts
------------
metric · counter · gauge · histogram · bucket · label · series · cardinality ·
percentile / quantile · RED method · instrumentation · exposition format

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–2. 05_design_patterns (decorators).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/11_observability/src/metrics_and_instrumentation.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k metrics_and_instrumentation

Try it yourself
---------------
1. Add a ``Summary``-style metric that keeps the last 1,000 observations and computes
   exact percentiles. What does it cost in memory, and why can't you add up summaries
   from several servers (but can add histograms)?
2. Choose buckets for an API whose target is "95% of requests under 300 ms". Which
   bucket boundaries matter most?
3. Install ``prometheus_client`` and rewrite ``instrument`` with its ``Counter`` and
   ``Histogram``. Compare the ``/metrics`` output with ``Registry.render()``.

Further reading
---------------
- Prometheus metric types:   https://prometheus.io/docs/concepts/metric_types/
- Exposition format:         https://prometheus.io/docs/instrumenting/exposition_formats/
- Histograms and percentiles: https://prometheus.io/docs/practices/histograms/
- Naming and label best practices: https://prometheus.io/docs/practices/naming/
- Tom Wilkie, "The RED Method": https://grafana.com/blog/2018/08/02/the-red-method-how-to-instrument-your-services/
- Gil Tene, "How NOT to Measure Latency" (why averages lie): https://www.youtube.com/watch?v=lJ8ydIuPFeU
"""

from __future__ import annotations

import bisect
import contextlib
import functools
import random
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")
LabelValues = tuple[str, ...]

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)  # seconds


class CardinalityError(Exception):
    """Too many distinct label combinations: usually an unbounded label like user_id."""


# ======================================================================================
# Metric types
# ======================================================================================


class _Metric:
    kind = "untyped"

    def __init__(
        self, name: str, help_text: str, labels: Sequence[str] = (), max_series: int = 100
    ) -> None:
        self.name = name
        self.help = help_text
        self.labels = tuple(labels)
        self.max_series = max_series
        self._lock = threading.Lock()  # metrics are updated from many threads at once

    def _key(self, label_values: dict[str, str]) -> LabelValues:
        if set(label_values) != set(self.labels):
            raise ValueError(f"{self.name} needs labels {self.labels}, got {tuple(label_values)}")
        return tuple(str(label_values[label]) for label in self.labels)

    def _check_cardinality(self, series: Mapping[LabelValues, object], key: LabelValues) -> None:
        if key not in series and len(series) >= self.max_series:
            raise CardinalityError(
                f"{self.name}: more than {self.max_series} label combinations; is a label unbounded?"
            )

    def _label_text(self, key: LabelValues, extra: str = "") -> str:
        parts = [f'{label}="{value}"' for label, value in zip(self.labels, key, strict=True)]
        if extra:
            parts.append(extra)
        return "{" + ",".join(parts) + "}" if parts else ""

    def render(self) -> list[str]:
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.kind}"]


class Counter(_Metric):
    kind = "counter"

    def __init__(
        self, name: str, help_text: str, labels: Sequence[str] = (), max_series: int = 100
    ) -> None:
        super().__init__(name, help_text, labels, max_series)
        self._values: dict[LabelValues, float] = {}

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        if amount < 0:
            raise ValueError("counters only go up; use a Gauge for values that can fall")
        key = self._key(labels)
        with self._lock:
            self._check_cardinality(self._values, key)
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: str) -> float:
        return self._values.get(self._key(labels), 0.0)

    def render(self) -> list[str]:
        return super().render() + [
            f"{self.name}{self._label_text(k)} {v:g}" for k, v in sorted(self._values.items())
        ]


class Gauge(_Metric):
    kind = "gauge"

    def __init__(
        self, name: str, help_text: str, labels: Sequence[str] = (), max_series: int = 100
    ) -> None:
        super().__init__(name, help_text, labels, max_series)
        self._values: dict[LabelValues, float] = {}

    def set(self, value: float, **labels: str) -> None:
        key = self._key(labels)
        with self._lock:
            self._check_cardinality(self._values, key)
            self._values[key] = value

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = self._key(labels)
        with self._lock:
            self._check_cardinality(self._values, key)
            self._values[key] = self._values.get(key, 0.0) + amount

    def dec(self, amount: float = 1.0, **labels: str) -> None:
        self.inc(-amount, **labels)

    def value(self, **labels: str) -> float:
        return self._values.get(self._key(labels), 0.0)

    def render(self) -> list[str]:
        return super().render() + [
            f"{self.name}{self._label_text(k)} {v:g}" for k, v in sorted(self._values.items())
        ]


class Histogram(_Metric):
    """Counts observations per bucket ("how many took <= 0.1 s?"), plus their sum and count."""

    kind = "histogram"

    def __init__(
        self,
        name: str,
        help_text: str,
        labels: Sequence[str] = (),
        buckets: Sequence[float] = DEFAULT_BUCKETS,
        max_series: int = 100,
    ) -> None:
        super().__init__(name, help_text, labels, max_series)
        if list(buckets) != sorted(set(buckets)):
            raise ValueError("buckets must be increasing and unique")
        self.buckets = tuple(buckets)
        self._counts: dict[LabelValues, list[int]] = {}  # per bucket, plus one for +Inf
        self._sums: dict[LabelValues, float] = {}

    def observe(self, value: float, **labels: str) -> None:
        key = self._key(labels)
        index = bisect.bisect_left(self.buckets, value)  # first bucket with upper bound >= value
        with self._lock:
            self._check_cardinality(self._counts, key)
            counts = self._counts.setdefault(key, [0] * (len(self.buckets) + 1))
            counts[index] += 1
            self._sums[key] = self._sums.get(key, 0.0) + value

    def count(self, **labels: str) -> int:
        return sum(self._counts.get(self._key(labels), []))

    def mean(self, **labels: str) -> float:
        key = self._key(labels)
        total = self.count(**labels)
        return self._sums.get(key, 0.0) / total if total else 0.0

    def quantile(self, q: float, **labels: str) -> float:
        """Estimate a percentile the way Prometheus's histogram_quantile() does: find the
        bucket holding the q-th observation, then interpolate linearly inside it."""
        if not 0 <= q <= 1:
            raise ValueError("q must be between 0 and 1")
        counts = self._counts.get(self._key(labels))
        if not counts or sum(counts) == 0:
            return float("nan")
        rank = q * sum(counts)
        cumulative = 0
        for i, bucket_count in enumerate(counts):
            if cumulative + bucket_count >= rank and bucket_count > 0:
                if i == len(self.buckets):  # the +Inf bucket: the best answer is its lower bound
                    return self.buckets[-1]
                lower = self.buckets[i - 1] if i > 0 else 0.0
                upper = self.buckets[i]
                return lower + (upper - lower) * (rank - cumulative) / bucket_count
            cumulative += bucket_count
        return self.buckets[-1]

    def render(self) -> list[str]:
        lines = super().render()
        for key, counts in sorted(self._counts.items()):
            cumulative = 0
            for bound, bucket_count in zip((*self.buckets, float("inf")), counts, strict=True):
                cumulative += bucket_count  # Prometheus buckets are cumulative: "<= bound"
                le = "+Inf" if bound == float("inf") else f"{bound:g}"
                le_label = 'le="' + le + '"'  # (nested quotes in f-strings need Python 3.12+)
                lines.append(f"{self.name}_bucket{self._label_text(key, le_label)} {cumulative}")
            lines.append(f"{self.name}_sum{self._label_text(key)} {self._sums[key]:g}")
            lines.append(f"{self.name}_count{self._label_text(key)} {cumulative}")
        return lines


# ======================================================================================
# Registry and exposition
# ======================================================================================


class Registry:
    def __init__(self) -> None:
        self._metrics: dict[str, _Metric] = {}

    def register(self, metric: _Metric) -> None:
        if metric.name in self._metrics:
            raise ValueError(f"metric {metric.name!r} is already registered")
        self._metrics[metric.name] = metric

    def counter(self, name: str, help_text: str, labels: Sequence[str] = ()) -> Counter:
        metric = Counter(name, help_text, labels)
        self.register(metric)
        return metric

    def gauge(self, name: str, help_text: str, labels: Sequence[str] = ()) -> Gauge:
        metric = Gauge(name, help_text, labels)
        self.register(metric)
        return metric

    def histogram(
        self,
        name: str,
        help_text: str,
        labels: Sequence[str] = (),
        buckets: Sequence[float] = DEFAULT_BUCKETS,
    ) -> Histogram:
        metric = Histogram(name, help_text, labels, buckets)
        self.register(metric)
        return metric

    def render(self) -> str:
        """The text a ``/metrics`` endpoint returns for Prometheus to scrape."""
        return (
            "\n".join(line for metric in self._metrics.values() for line in metric.render()) + "\n"
        )


# ======================================================================================
# Instrumentation: RED metrics for any function
# ======================================================================================


def instrument(
    requests: Counter,
    duration: Histogram,
    in_flight: Gauge,
    operation: str,
    clock: Callable[[], float] = time.perf_counter,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Rate (requests_total), Errors (outcome="error"), Duration (a histogram)."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            in_flight.inc(operation=operation)
            start = clock()
            outcome = "error"
            try:
                result = func(*args, **kwargs)
                outcome = "ok"
                return result
            finally:  # recorded on success AND on failure
                duration.observe(clock() - start, operation=operation)
                requests.inc(operation=operation, outcome=outcome)
                in_flight.dec(operation=operation)

        return wrapper

    return decorator


# ======================================================================================
# Demo: a checkout whose latency we simulate with a fake clock
# ======================================================================================


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def main() -> None:
    registry = Registry()
    requests = registry.counter(
        "shop_requests_total",
        "Requests handled, by operation and outcome.",
        ["operation", "outcome"],
    )
    duration = registry.histogram(
        "shop_request_duration_seconds",
        "Request latency.",
        ["operation"],
        buckets=(0.05, 0.1, 0.25, 0.5, 1.0),
    )
    in_flight = registry.gauge(
        "shop_requests_in_flight", "Requests being handled right now.", ["operation"]
    )
    clock, rng = FakeClock(), random.Random(7)

    @instrument(requests, duration, in_flight, "checkout", clock=clock)
    def checkout(latency: float, fail: bool) -> str:
        clock.now += latency  # pretend the work took this long
        if fail:
            raise RuntimeError("payment provider error")
        return "ok"

    # 95 fast requests and 5 very slow ones; 2 of them fail.
    latencies = [rng.uniform(0.02, 0.09) for _ in range(95)] + [
        rng.uniform(0.6, 0.95) for _ in range(5)
    ]
    for i, latency in enumerate(latencies):
        with contextlib.suppress(RuntimeError):  # failures are counted by @instrument
            checkout(latency, fail=i % 40 == 39)

    ok, errors = (
        requests.value(operation="checkout", outcome="ok"),
        requests.value(operation="checkout", outcome="error"),
    )
    print(
        f"RED: rate={ok + errors:g} requests, errors={errors:g} ({errors / (ok + errors):.0%}), duration below"
    )
    print(f"  mean={duration.mean(operation='checkout') * 1000:.0f} ms   (looks fine...)")
    for q in (0.5, 0.95, 0.99):
        print(f"  p{int(q * 100):<2} ~ {duration.quantile(q, operation='checkout') * 1000:.0f} ms")
    print("  -> the mean hides that the slowest 5% of users wait over half a second")

    print("\n— cardinality guard —")
    per_user = Counter("logins_total", "Logins by user (a BAD idea).", ["user_id"], max_series=50)
    try:
        for user_id in range(1000):
            per_user.inc(user_id=str(user_id))
    except CardinalityError as err:
        print("  ", err)

    print("\n— /metrics (Prometheus text format) —")
    for line in registry.render().splitlines():
        print("  ", line)


if __name__ == "__main__":
    main()
