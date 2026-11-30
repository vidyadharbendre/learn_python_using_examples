"""Milestone 3b: running tasks in order, with retries, fail-fast or keep-going, and a report.

Statuses
--------
``ok``                 the command succeeded (possibly after retries)
``failed``             it failed on every attempt (non-zero exit, timeout, not found)
``up_to_date``         skipped: its outputs are newer than its inputs (milestone 4)
``blocked``            skipped: a dependency failed or was blocked
``not_run``            skipped: an earlier task failed and ``keep_going`` is off
``dry_run``            not executed: ``--dry-run`` only shows what would run
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from lpe.common.errors import ExternalServiceError
from lpe.common.logging import get_logger
from lpe.common.retry import RetryPolicy, retry_call
from lpe.common.time import Clock, SystemClock

from .executor import CommandResult, Executor, SubprocessExecutor
from .freshness import is_up_to_date
from .graph import execution_order
from .taskfile import Task, TaskFile, TaskfileError

log = get_logger(component="taskrunner")


class TaskStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    UP_TO_DATE = "up_to_date"
    BLOCKED = "blocked"
    NOT_RUN = "not_run"
    DRY_RUN = "dry_run"


@dataclass(frozen=True)
class TaskResult:
    name: str
    status: TaskStatus
    attempts: int = 0
    duration: float = 0.0
    command: list[str] = field(default_factory=list)
    detail: str = ""  # the tail of stderr for failures, or why it was skipped


@dataclass(frozen=True)
class RunReport:
    results: list[TaskResult]

    @property
    def ok(self) -> bool:
        return all(
            r.status not in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.NOT_RUN)
            for r in self.results
        )

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def by_name(self) -> dict[str, TaskResult]:
        return {r.name: r for r in self.results}


class _CommandFailed(ExternalServiceError):  # retryable, so lpe.common.retry will retry it
    def __init__(self, result: CommandResult) -> None:
        reason = "timed out" if result.timed_out else f"exit code {result.returncode}"
        super().__init__(reason)
        self.result = result


def _tail(text: str, lines: int = 5) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


class Runner:
    def __init__(
        self,
        taskfile: TaskFile,
        root: Path,
        *,
        executor: Executor | None = None,
        keep_going: bool = False,
        dry_run: bool = False,
        force: bool = False,
        retry_delay: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        clock: Clock | None = None,
    ) -> None:
        self.taskfile = taskfile
        self.root = root
        self.executor = executor or SubprocessExecutor()
        self.keep_going = keep_going
        self.dry_run = dry_run
        self.force = force
        self.retry_delay = retry_delay
        self.sleep = sleep
        self.clock = clock or SystemClock()

    def targets_or_default(self, targets: list[str]) -> list[str]:
        if targets:
            return targets
        if self.taskfile.default is None:
            raise TaskfileError("no task given and no `default` in the task file")
        return [self.taskfile.default]

    def run(self, targets: list[str]) -> RunReport:
        order = execution_order(self.taskfile, self.targets_or_default(targets))
        results: dict[str, TaskResult] = {}
        stop = False
        for name in order:
            task = self.taskfile.tasks[name]
            command = self.taskfile.expand(task, self.root)
            bad_deps = [
                d
                for d in task.deps
                if results[d].status in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.NOT_RUN)
            ]
            if stop:
                results[name] = TaskResult(
                    name, TaskStatus.NOT_RUN, command=command, detail="an earlier task failed"
                )
            elif bad_deps:
                results[name] = TaskResult(
                    name,
                    TaskStatus.BLOCKED,
                    command=command,
                    detail=f"dependency failed: {', '.join(bad_deps)}",
                )
            elif self.dry_run:
                results[name] = TaskResult(name, TaskStatus.DRY_RUN, command=command)
            elif not self.force and is_up_to_date(task, self.root):
                results[name] = TaskResult(
                    name,
                    TaskStatus.UP_TO_DATE,
                    command=command,
                    detail="outputs are newer than inputs",
                )
            else:
                results[name] = self._execute(task, command)
                stop = results[name].status is TaskStatus.FAILED and not self.keep_going
            log.info(
                "task_finished",
                task=name,
                status=str(results[name].status),
                attempts=results[name].attempts,
            )
        return RunReport([results[name] for name in order])

    def _execute(self, task: Task, command: list[str]) -> TaskResult:
        attempts = 0

        def attempt() -> CommandResult:
            nonlocal attempts
            attempts += 1
            result = self.executor.run(command, cwd=self.root, env=task.env, timeout=task.timeout)
            if not result.ok:
                raise _CommandFailed(result)
            return result

        policy = RetryPolicy(attempts=task.retries + 1, base_delay=self.retry_delay, jitter=0)
        start = self.clock.monotonic()
        try:
            retry_call(
                attempt,
                policy,
                sleep=self.sleep,
                on_retry=lambda n, err, delay: log.warning(
                    "task_retry", task=task.name, attempt=n, error=str(err), delay=delay
                ),
            )
        except _CommandFailed as err:
            detail = _tail(err.result.stderr) or err.message
            return TaskResult(
                task.name,
                TaskStatus.FAILED,
                attempts,
                self.clock.monotonic() - start,
                command,
                detail,
            )
        return TaskResult(
            task.name, TaskStatus.OK, attempts, self.clock.monotonic() - start, command
        )
