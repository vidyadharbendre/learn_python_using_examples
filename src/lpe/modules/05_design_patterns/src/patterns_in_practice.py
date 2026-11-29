"""
Lesson 6 — Patterns in Practice: An Expense Approval Workflow
=============================================================

Module 05_design_patterns · Lesson 6 of 6 · Previous: decorators_and_proxies.py · Next module: 06_asyncio_concurrency

Real code rarely uses one pattern alone. This lesson builds a small expense approval
system where each pattern solves one specific problem:

=========================  ===========================================================
Problem                    Pattern
=========================  ===========================================================
Who may approve what?      **Chain of Responsibility**: each approver decides or passes
Which status changes are   **State machine** (table-driven): ``DRAFT -> SUBMITTED ->``
allowed?                   ``APPROVED -> PAID``, and nothing else
Who needs to know?         **Observer**: audit log and notifications subscribe
Approval limits differ     **Factory**: ``build_chain(policy)`` builds the chain from a
per company                config dict
=========================  ===========================================================

What you will learn
-------------------
- **Chain of Responsibility**: a list of small rules, tried in order, where the first that
  returns a ``Decision`` wins. Adding a rule means adding a class, not an ``elif``.
- A **table-driven state machine** with an enum and a dict of allowed transitions: the
  Pythonic, simpler alternative to the classic one-class-per-state *State* pattern.
- Combining patterns without over-engineering, and recognizing when **not** to use one.

Key concepts
------------
chain of responsibility · state machine · transition table · observer · factory ·
composition root · "patterns are a vocabulary, not a goal"

Prerequisites
-------------
- Python 3.11 or newer (``StrEnum``). Lessons 1–5.
- Nothing to install: standard library only.

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/patterns_in_practice.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k patterns_in_practice

Try it yourself
---------------
1. Add a rule: travel expenses over 2,000 always need the director, even if the manager's
   limit is higher. Where does it go in the chain, and why does order matter?
2. Add a ``CANCELLED`` status reachable from ``DRAFT`` and ``SUBMITTED`` only. How many
   lines changed? Compare with writing ``if status == ... and new == ...`` checks.
3. Add a subscriber that emails the employee when their expense is rejected.
4. Which pattern here would you remove if the company had only one approval rule?

Further reading
---------------
- Chain of Responsibility: https://refactoring.guru/design-patterns/chain-of-responsibility
- State pattern:           https://refactoring.guru/design-patterns/state
- Finite-state machines:   https://en.wikipedia.org/wiki/Finite-state_machine
- Jack Diederich, "Stop Writing Classes" (PyCon 2012):
  https://www.youtube.com/watch?v=o9pEzgHorH0
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

# ======================================================================================
# STATE MACHINE: the allowed status changes, as data
# ======================================================================================


class Status(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"
    PAID = "paid"


ALLOWED_TRANSITIONS: Mapping[Status, frozenset[Status]] = {
    Status.DRAFT: frozenset({Status.SUBMITTED}),
    Status.SUBMITTED: frozenset({Status.APPROVED, Status.REJECTED}),
    Status.REJECTED: frozenset({Status.DRAFT}),  # fix it and try again
    Status.APPROVED: frozenset({Status.PAID}),
    Status.PAID: frozenset(),  # final state
}


class InvalidTransition(Exception):
    pass


@dataclass
class Expense:
    expense_id: str
    employee: str
    amount: Decimal
    category: str
    has_receipt: bool = True
    status: Status = Status.DRAFT
    history: list[str] = field(default_factory=list)

    def move_to(self, new_status: Status, note: str = "") -> None:
        if new_status not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransition(f"{self.expense_id}: cannot go {self.status} -> {new_status}")
        self.history.append(f"{self.status} -> {new_status}" + (f" ({note})" if note else ""))
        self.status = new_status


# ======================================================================================
# CHAIN OF RESPONSIBILITY: approvers tried in order; the first to decide wins
# ======================================================================================


@dataclass(frozen=True)
class Decision:
    approved: bool
    by: str
    reason: str


class Approver(Protocol):
    def review(self, expense: Expense) -> Decision | None:
        """Return a Decision, or None to pass the expense to the next approver."""
        ...


@dataclass(frozen=True)
class ReceiptRequired:
    over: Decimal

    def review(self, expense: Expense) -> Decision | None:
        if expense.amount > self.over and not expense.has_receipt:
            return Decision(False, "policy", f"receipt required over {self.over}")
        return None


@dataclass(frozen=True)
class AutoApprove:
    under: Decimal

    def review(self, expense: Expense) -> Decision | None:
        if expense.amount < self.under:
            return Decision(True, "auto", f"under {self.under}")
        return None


@dataclass(frozen=True)
class LimitApprover:
    """A person (manager, director, ...) who can approve up to a limit."""

    role: str
    limit: Decimal

    def review(self, expense: Expense) -> Decision | None:
        if expense.amount <= self.limit:
            return Decision(True, self.role, f"within {self.role} limit {self.limit}")
        return None


@dataclass(frozen=True)
class RejectEverything:
    """The end of the chain: nobody could approve it, so it's rejected."""

    reason: str = "exceeds every approval limit"

    def review(self, expense: Expense) -> Decision | None:
        return Decision(False, "policy", self.reason)


class ApprovalChain:
    def __init__(self, approvers: list[Approver]) -> None:
        if not approvers:
            raise ValueError("an approval chain needs at least one approver")
        self._approvers = approvers

    def decide(self, expense: Expense) -> Decision:
        for approver in self._approvers:
            decision = approver.review(expense)
            if decision is not None:
                return decision
        return Decision(False, "policy", "no approver made a decision")


# ======================================================================================
# FACTORY: build the chain from configuration (e.g. loaded with pydantic, module 04)
# ======================================================================================

DEFAULT_POLICY: Mapping[str, str] = {
    "receipt_required_over": "25",
    "auto_approve_under": "50",
    "manager_limit": "1000",
    "director_limit": "10000",
}


def build_chain(policy: Mapping[str, str] = DEFAULT_POLICY) -> ApprovalChain:
    def amount(key: str) -> Decimal:
        return Decimal(policy[key])

    approvers: list[Approver] = [ReceiptRequired(amount("receipt_required_over"))]
    if "auto_approve_under" in policy:  # optional rule
        approvers.append(AutoApprove(amount("auto_approve_under")))
    approvers += [
        LimitApprover("manager", amount("manager_limit")),
        LimitApprover("director", amount("director_limit")),
        RejectEverything(),
    ]
    return ApprovalChain(approvers)


# ======================================================================================
# OBSERVER + the workflow that ties it all together
# ======================================================================================


@dataclass(frozen=True)
class StatusChanged:
    expense_id: str
    old: Status
    new: Status
    note: str


Listener = Callable[[StatusChanged], None]


class ExpenseWorkflow:
    def __init__(self, chain: ApprovalChain, listeners: list[Listener] | None = None) -> None:
        self._chain = chain
        self._listeners = list(listeners or [])

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def _move(self, expense: Expense, new: Status, note: str = "") -> None:
        old = expense.status
        expense.move_to(new, note)  # the state machine enforces the rules
        for listener in self._listeners:
            listener(StatusChanged(expense.expense_id, old, new, note))

    def submit(self, expense: Expense) -> Decision:
        self._move(expense, Status.SUBMITTED)
        decision = self._chain.decide(expense)
        outcome = Status.APPROVED if decision.approved else Status.REJECTED
        self._move(expense, outcome, f"{decision.by}: {decision.reason}")
        return decision

    def pay(self, expense: Expense) -> None:
        self._move(expense, Status.PAID)

    def reopen(self, expense: Expense) -> None:
        self._move(expense, Status.DRAFT, "reopened")


def main() -> None:
    audit: list[str] = []
    workflow = ExpenseWorkflow(build_chain())
    workflow.subscribe(
        lambda e: audit.append(f"{e.expense_id}: {e.old} -> {e.new} {e.note}".strip())
    )

    expenses = [
        Expense("E-1", "ada", Decimal("12.00"), "meals"),
        Expense("E-2", "lin", Decimal("640.00"), "hardware"),
        Expense("E-3", "sam", Decimal("4200.00"), "travel"),
        Expense("E-4", "kim", Decimal("80.00"), "taxi", has_receipt=False),
        Expense("E-5", "max", Decimal("25000.00"), "conference"),
    ]
    for expense in expenses:
        decision = workflow.submit(expense)
        verdict = "APPROVED" if decision.approved else "REJECTED"
        print(
            f"{expense.expense_id} {expense.amount:>9} -> {verdict:8} by {decision.by:8} ({decision.reason})"
        )

    workflow.pay(expenses[0])
    try:
        workflow.pay(expenses[3])  # rejected expenses can't be paid
    except InvalidTransition as err:
        print("error:", err)

    # The rejected taxi ride: reopen, attach the receipt, resubmit.
    expenses[3].has_receipt = True
    workflow.reopen(expenses[3])
    print("E-4 resubmitted ->", workflow.submit(expenses[3]))

    print("\naudit log:")
    for line in audit:
        print("  ", line)


if __name__ == "__main__":
    main()
