# 11_observability — Knowing What Your System Is Doing, and Why

The twelfth module in the learning path. Code that works on your laptop will, in
production, be slow for some users, fail for others, and surprise you in ways no test
predicted. **Observability** is what lets you find out what's happening from the
outside: which requests are failing, where the time goes, and whether users are
actually affected, *without* adding print statements and redeploying.

```
             metrics: "THAT something is wrong"      ─► dashboards, SLOs, alerts
  your   ─┬─ logs:    "WHAT happened, and why"        ─► search by request_id / trace_id
 service  └─ traces:  "WHERE the time went"           ─► waterfall of one request
                 └── all three share request_id + trace_id, so you can jump between them
```

## Goals

By the end of this module you should be able to:

- Use Python's `logging` correctly: per-module loggers, levels, handlers, one central config.
- Emit **structured** JSON logs with structlog, with request context and no secrets.
- Instrument code with **counters, gauges, and histograms**, read percentiles, and avoid
  high-cardinality labels.
- Record **traces** with nested spans and propagate them across services (`traceparent`).
- Write **health checks** that never hang, define **SLOs**, track **error budgets**, and
  alert on **burn rate**.
- Instrument a service at one point and debug a failure from metrics, to logs, to trace.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–10** | decorators (05), asyncio and contextvars (06, 08), retries and timeouts (07), health endpoints (08) | earlier module READMEs |
| **Python 3.11+** | `asyncio.TaskGroup`, `asyncio.timeout`, `datetime.UTC` | `python3 --version` |
| **structlog** | Project dependency, used for structured logging (lessons 2, 6) | `python -c "import structlog"` |

**Nothing else to install.** Metrics and tracing are built from scratch, with the same
concepts, names, and formats as **Prometheus** and **OpenTelemetry**, so that the real
libraries (`prometheus_client`, `opentelemetry-sdk`) will feel familiar. Each lesson's
exercises suggest trying the real library.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_11_observability.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`logging_fundamentals.py`](src/logging_fundamentals.py) | a shop's payments and inventory loggers | `getLogger(__name__)`, levels, handlers, propagation, `logger.exception`, `dictConfig`, `NullHandler`, `caplog` |
| 2 | [`structured_logging.py`](src/structured_logging.py) | checkout requests as JSON events | structlog processors, JSON/console renderers, `bind`, `bound_contextvars`, redaction |
| 3 | [`metrics_and_instrumentation.py`](src/metrics_and_instrumentation.py) | RED metrics for a checkout | `Counter`, `Gauge`, `Histogram`, percentiles, cardinality guard, `@instrument`, Prometheus text format |
| 4 | [`tracing_spans.py`](src/tracing_spans.py) | a checkout calling a bank service | spans, trace/span IDs, `ContextVar`, error status, `traceparent` inject/extract, waterfall |
| 5 | [`health_and_slos.py`](src/health_and_slos.py) | readiness checks and a 99.9% SLO | concurrent checks with timeouts, SLIs, error budgets, burn rate, multi-window alerts |
| 6 | [`observability_in_practice.py`](src/observability_in_practice.py) | an instrumented checkout service | one instrumentation point, log/trace correlation, SLO report, metrics → logs → trace |

## How to study each lesson

1. **Read** the header, then run the demo. Every demo uses a fake clock or fixed seed,
   so your output matches the lesson exactly:
   ```bash
   python src/lpe/modules/11_observability/src/health_and_slos.py
   ```
2. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_11_observability.py -k structured_logging -v
   ```
3. **Read the output like an on-call engineer.** In lesson 6, start from the metrics,
   pick a failed request in the logs, and follow its `trace_id` to the trace.
4. **Break it on purpose**: remove the redaction processor, add a `user_id` label, delete
   the short alert window, and see which test or which output line tells you.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): observe the orders service from module 08

Take `08_fastapi_service/src/service_in_practice.py` (or your own service) and add:

1. **Logs**: a structlog configuration with JSON output, `request_id` and `trace_id` on
   every line, and redaction of the `X-API-Key` header.
2. **Metrics**: `http_requests_total{method,route,status}` and
   `http_request_duration_seconds{route}` from a middleware, served at `/metrics` in
   Prometheus format. Use the *route template* (`/v1/orders/{order_id}`), not the raw path:
   why?
3. **Traces**: a root span per request (continuing an incoming `traceparent`), and child
   spans around repository calls.
4. **Health**: `/health/live` and `/health/ready`, where readiness checks the repository
   with a timeout.
5. **SLO**: 99.5% of `POST /v1/orders` succeed; compute the error budget from your metrics.
6. Test that every log line has a `trace_id`, that `/metrics` contains your series, and
   that a failing repository makes readiness return 503.

## Notes and common pitfalls

- **Use `logging.getLogger(__name__)`** in every module; configure handlers *once*, in
  the application, never in library code.
- **An application's `dictConfig` resets child loggers' handlers** (e.g. a library's
  `NullHandler`), by design: the application owns the configuration.
- **Don't log the same error at every level of the stack.** Log it once, where it's
  handled, with `logger.exception` (or `exc_info=True`) for the traceback.
- **Use event names, not sentences** (`payment_declined`, plus keys), so logs can be queried.
- **Never log secrets or personal data**: passwords, tokens, card numbers, full request
  bodies. Redact centrally, in a processor, so nobody can forget.
- **Averages hide pain.** Report p95/p99 latency; a 90 ms mean can hide 1-second requests.
- **Labels must have a small, fixed set of values.** `user_id`, `order_id`, or raw URLs
  as labels create unbounded series and can take down a metrics server.
- **Counters only go up**; rates come from the metrics backend (`rate()` in Prometheus).
- **Liveness must not check dependencies**, or one database outage restarts every instance.
- **Every health check needs a timeout**, and they should run concurrently.
- **Alert on symptoms users feel (SLO burn), not on every cause** (CPU at 80%).
- **Propagate context**: forward `traceparent` and request IDs on every outgoing call,
  or the trace stops at your service boundary.

## Further reading

- [Python Logging HOWTO](https://docs.python.org/3/howto/logging.html) and [cookbook](https://docs.python.org/3/howto/logging-cookbook.html)
- [structlog documentation](https://www.structlog.org/en/stable/)
- [Prometheus: metric types](https://prometheus.io/docs/concepts/metric_types/) and [naming practices](https://prometheus.io/docs/practices/naming/)
- [OpenTelemetry concepts](https://opentelemetry.io/docs/concepts/) and [Python](https://opentelemetry.io/docs/languages/python/)
- [W3C Trace Context](https://www.w3.org/TR/trace-context/)
- [Google SRE book: Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/) and [Service Level Objectives](https://sre.google/sre-book/service-level-objectives/)
- [Google SRE workbook: Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)
- Charity Majors, Liz Fong-Jones, George Miranda: *Observability Engineering* (O'Reilly, 2022)
- Next: [`12_clean_architecture`](../12_clean_architecture/README.md)
