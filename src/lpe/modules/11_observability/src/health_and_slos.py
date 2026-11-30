"""
Lesson 5 — Health Checks, SLOs, Error Budgets, and Burn-Rate Alerts
===================================================================

Module 11_observability · Lesson 5 of 6 · Previous: tracing_spans.py · Next: observability_in_practice.py

Signals are only useful if they lead to the right action. This lesson turns them into
decisions:

- **Health checks** answer "should this instance get traffic?" (readiness) and "should
  it be restarted?" (liveness), quickly, even when a dependency hangs.
- **SLOs** (service level objectives) answer "is the service good enough for users?"
  with a target like "99.9% of checkout requests succeed over 30 days".
- The **error budget** is what that target allows: at 99.9%, 1 in 1,000 requests may
  fail. Spend it slowly and all is well; spend it fast and someone should look **now**.
- **Burn-rate alerts** page a human only when the budget is being spent fast enough to
  matter, instead of on every blip (alert fatigue) or too late (angry users).

What you will learn
-------------------
- Running health checks **concurrently** with a **timeout each**, marking dependencies
  *critical* (not ready without it) or *non-critical* (degraded, still serving).
- SLIs (service level indicators): the fraction of **good** events, for availability
  ("not a 5xx") and latency ("under 300 ms").
- Error budget arithmetic: allowed bad events, budget consumed, budget remaining.
- **Burn rate** = observed error rate / allowed error rate. A burn rate of 1 uses the
  budget up exactly at the end of the window; 14.4 uses 2% of a 30-day budget in 1 hour.
- **Multi-window alerts** (from Google's SRE workbook): page when *both* a long window
  (1 h) and a short window (5 min) burn fast. The long one proves it matters; the short
  one proves it's still happening, so the alert stops soon after the fix.
- An injected clock, so a 30-day window and a 10-minute incident can be simulated in
  milliseconds.

Key concepts
------------
liveness vs readiness · critical dependency · degraded mode · SLI · SLO · SLA ·
error budget · burn rate · multi-window multi-burn-rate alert · alert fatigue

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 06_asyncio_concurrency (TaskGroup, timeouts).
  08_fastapi_service/routers_and_structure.py (health endpoints).
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/11_observability/src/health_and_slos.py

How to test
-----------
::

    python -m pytest tests/modules/test_11_observability.py -k health_and_slos

Try it yourself
---------------
1. Add the "ticket" tier from the SRE workbook: burn rate above 6 over 6 hours *and*
   30 minutes opens a ticket instead of paging. Simulate a slow leak that triggers it.
2. Your SLO is 99.9% and you have 40% of the budget left with 10 days to go. Should the
   team ship a risky migration this week? What would you check first?
3. Make a non-critical check *flap* (fail every other time). Should readiness flap too?
   How would you smooth it?

Further reading
---------------
- Google SRE book, "Service Level Objectives": https://sre.google/sre-book/service-level-objectives/
- Google SRE workbook, "Alerting on SLOs" (burn rates, multiple windows):
  https://sre.google/workbook/alerting-on-slos/
- Google SRE workbook, "Implementing SLOs": https://sre.google/workbook/implementing-slos/
- Kubernetes probes: https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/
"""

from __future__ import annotations

import asyncio
import bisect
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

Clock = Callable[[], float]
MINUTE, HOUR, DAY = 60.0, 3600.0, 86400.0

# ======================================================================================
# Health checks
# ======================================================================================

CheckStatus = Literal["pass", "fail", "timeout"]


@dataclass(frozen=True)
class HealthCheck:
    name: str
    probe: Callable[[], Awaitable[None]]  # raises (or hangs) when unhealthy
    critical: bool = True
    timeout: float = 1.0


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    critical: bool
    detail: str = ""


@dataclass(frozen=True)
class HealthReport:
    status: Literal["ready", "degraded", "not_ready"]
    checks: list[CheckResult]

    @property
    def http_status(self) -> int:
        return 503 if self.status == "not_ready" else 200  # degraded still gets traffic


async def _run_check(check: HealthCheck) -> CheckResult:
    try:
        async with asyncio.timeout(check.timeout):  # a hung dependency must not hang /health
            await check.probe()
    except TimeoutError:
        return CheckResult(check.name, "timeout", check.critical, f"no answer in {check.timeout}s")
    except Exception as err:
        return CheckResult(check.name, "fail", check.critical, f"{type(err).__name__}: {err}")
    return CheckResult(check.name, "pass", check.critical)


async def readiness(checks: list[HealthCheck]) -> HealthReport:
    """All checks at once, so the total time is the slowest check, not their sum."""
    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(_run_check(c)) for c in checks]
    results = [t.result() for t in tasks]
    if any(r.critical and r.status != "pass" for r in results):
        return HealthReport("not_ready", results)
    if any(r.status != "pass" for r in results):
        return HealthReport("degraded", results)
    return HealthReport("ready", results)


def liveness() -> dict[str, str]:
    """Only "is this process able to run code?". Never check dependencies here: if the
    database is down, restarting every instance won't fix it and makes things worse."""
    return {"status": "alive"}


# ======================================================================================
# SLIs, SLOs, and error budgets
# ======================================================================================


@dataclass
class EventLog:
    """Timestamped good/bad events (in production: counters in a metrics system)."""

    times: list[float] = field(default_factory=list)  # kept sorted: events arrive in order
    bad_prefix: list[int] = field(
        default_factory=lambda: [0]
    )  # bad_prefix[i] = bad events among the first i

    def record(self, at: float, good: bool) -> None:
        self.times.append(at)
        self.bad_prefix.append(self.bad_prefix[-1] + (0 if good else 1))

    def window(self, now: float, seconds: float) -> tuple[int, int]:
        """(total, bad) in (now - seconds, now]. Binary search: fast even for millions of events."""
        lo = bisect.bisect_right(self.times, now - seconds)
        hi = bisect.bisect_right(self.times, now)
        return hi - lo, self.bad_prefix[hi] - self.bad_prefix[lo]


@dataclass(frozen=True)
class SLO:
    name: str
    target: float  # e.g. 0.999: 99.9% of events must be good
    window: float = 30 * DAY

    @property
    def allowed_error_rate(self) -> float:
        return 1 - self.target


@dataclass(frozen=True)
class BudgetStatus:
    total: int
    bad: int
    sli: float  # fraction of good events
    budget_allowed: float  # bad events the SLO allows for this many events
    budget_used: float  # fraction of the budget spent (can exceed 1)

    @property
    def budget_remaining(self) -> float:
        return 1 - self.budget_used


def budget(slo: SLO, events: EventLog, now: float) -> BudgetStatus:
    total, bad = events.window(now, slo.window)
    allowed = total * slo.allowed_error_rate
    return BudgetStatus(
        total=total,
        bad=bad,
        sli=1 - bad / total if total else 1.0,
        budget_allowed=allowed,
        budget_used=bad / allowed if allowed else 0.0,
    )


def burn_rate(slo: SLO, events: EventLog, now: float, seconds: float) -> float:
    total, bad = events.window(now, seconds)
    return (bad / total) / slo.allowed_error_rate if total else 0.0


# ======================================================================================
# Multi-window, multi-burn-rate alerting
# ======================================================================================


@dataclass(frozen=True)
class AlertRule:
    severity: Literal["page", "ticket"]
    long_window: float
    short_window: float
    threshold: float  # burn rate

    def describe(self) -> str:
        return f"{self.severity}: burn > {self.threshold:g} over {self.long_window / MINUTE:g}m and {self.short_window / MINUTE:g}m"


# 14.4x for 1 hour spends 2% of a 30-day budget. The short window is 1/12 of the long one.
PAGE_FAST_BURN = AlertRule("page", long_window=HOUR, short_window=5 * MINUTE, threshold=14.4)


def firing(rule: AlertRule, slo: SLO, events: EventLog, now: float) -> bool:
    long_burn = burn_rate(slo, events, now, rule.long_window)
    short_burn = burn_rate(slo, events, now, rule.short_window)
    return long_burn > rule.threshold and short_burn > rule.threshold


# ======================================================================================
# Demo
# ======================================================================================


def simulate(events: EventLog, start: float, end: float, per_minute: int, error_every: int) -> None:
    """``per_minute`` requests each minute; every ``error_every``-th one fails (0 = none)."""
    step = MINUTE / per_minute
    t, n = start, 0
    while t < end:
        n += 1
        events.record(t, good=not (error_every and n % error_every == 0))
        t += step


async def demo_health() -> None:
    async def database() -> None:
        await asyncio.sleep(0.001)

    async def payment_provider() -> None:
        await asyncio.sleep(10)  # hangs: only the timeout saves us

    async def recommendations() -> None:
        raise ConnectionError("recommendation service unreachable")

    checks = [
        HealthCheck("database", database),
        HealthCheck("recommendations", recommendations, critical=False),
        HealthCheck("payment_provider", payment_provider, timeout=0.05),
    ]
    for label, subset in (("recommendations down", checks[:2]), ("payment provider hangs", checks)):
        start = time.perf_counter()
        report = await readiness(subset)
        took = time.perf_counter() - start
        print(
            f"  {label:22} -> {report.status:9} HTTP {report.http_status} in {took * 1000:.0f} ms"
        )
        for result in report.checks:
            print(
                f"     {result.name:17} {result.status:7} {'(critical)' if result.critical else '':10} {result.detail}"
            )


def main() -> None:
    print("— readiness —")
    asyncio.run(demo_health())
    print("  liveness:", liveness())

    print("\n— SLO: 99.9% of checkouts succeed over 30 days —")
    slo = SLO("checkout availability", target=0.999)
    events = EventLog()
    simulate(events, 0, 10 * DAY, per_minute=100, error_every=5000)  # 10 quiet days: 0.02% errors
    now = 10 * DAY
    b = budget(slo, events, now)
    print(
        f"  after 10 quiet days: SLI {b.sli:.4%}, budget used {b.budget_used:.0%}, burn (1h) {burn_rate(slo, events, now, HOUR):.1f}"
    )

    print(f"\n— an incident: 20% of requests fail for 20 minutes ({PAGE_FAST_BURN.describe()}) —")
    incident_start, incident_end = now, now + 20 * MINUTE
    simulate(events, incident_start, incident_end, per_minute=100, error_every=5)
    simulate(
        events, incident_end, incident_end + 40 * MINUTE, per_minute=100, error_every=5000
    )  # fixed
    for minutes in (2, 5, 10, 20, 24, 26, 30, 60):
        t = incident_start + minutes * MINUTE
        long_burn = burn_rate(slo, events, t, HOUR)
        short_burn = burn_rate(slo, events, t, 5 * MINUTE)
        state = "PAGE" if firing(PAGE_FAST_BURN, slo, events, t) else "ok"
        print(f"  t+{minutes:2}m  burn 1h={long_burn:6.1f}  5m={short_burn:6.1f}  -> {state}")
    used_before = b.budget_used
    b = budget(slo, events, incident_end + 40 * MINUTE)
    print(
        f"  budget used: {used_before:.0%} before the incident, {b.budget_used:.0%} after it; "
        f"{b.budget_remaining:.0%} left for the rest of the 30 days"
    )


if __name__ == "__main__":
    main()
