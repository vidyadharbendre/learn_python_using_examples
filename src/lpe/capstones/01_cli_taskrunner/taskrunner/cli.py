"""Milestone 5: the command-line interface.

    taskrunner [-f tasks.toml] list
    taskrunner [-f tasks.toml] graph [TARGET ...]
    taskrunner [-f tasks.toml] run [TARGET ...] [--dry-run] [--keep-going] [--force] [--json]

Exit codes: 0 everything ok, 1 a task failed, 2 a problem with the task file or arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from lpe.common.logging import configure_logging

from .executor import Executor
from .graph import check_acyclic, execution_order
from .runner import Runner, RunReport, TaskStatus
from .taskfile import TaskfileError, load_taskfile

SYMBOLS = {
    TaskStatus.OK: "ok  ",
    TaskStatus.FAILED: "FAIL",
    TaskStatus.UP_TO_DATE: "skip",
    TaskStatus.BLOCKED: "----",
    TaskStatus.NOT_RUN: "----",
    TaskStatus.DRY_RUN: "plan",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taskrunner", description="Run tasks from a tasks.toml file."
    )
    parser.add_argument(
        "-f",
        "--file",
        type=Path,
        default=Path("tasks.toml"),
        help="task file (default: ./tasks.toml)",
    )
    parser.add_argument(
        "--log-level", default="WARNING", help="structured logs on stderr (default: WARNING)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list the tasks")
    graph = commands.add_parser("graph", help="show the order tasks would run in")
    graph.add_argument("targets", nargs="*")
    run = commands.add_parser("run", help="run tasks and their dependencies")
    run.add_argument("targets", nargs="*", help="tasks to run (default: the file's `default`)")
    run.add_argument("--dry-run", action="store_true", help="show what would run, run nothing")
    run.add_argument(
        "--keep-going",
        "-k",
        action="store_true",
        help="continue with independent tasks after a failure",
    )
    run.add_argument("--force", action="store_true", help="run tasks even if they are up to date")
    run.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def print_report(report: RunReport, out: TextIO) -> None:
    for r in report.results:
        attempts = f" ({r.attempts} attempts)" if r.attempts > 1 else ""
        print(
            f"[{SYMBOLS[r.status]}] {r.name}{attempts}  {' '.join(r.command) if r.status is TaskStatus.DRY_RUN else ''}".rstrip(),
            file=out,
        )
        if r.detail and r.status is not TaskStatus.DRY_RUN:
            for line in r.detail.splitlines():
                print(f"       {line}", file=out)
    counts = {status: sum(r.status is status for r in report.results) for status in TaskStatus}
    summary = ", ".join(f"{n} {status}" for status, n in counts.items() if n)
    print(f"{'OK' if report.ok else 'FAILED'}: {summary}", file=out)


def main(
    argv: list[str] | None = None, *, stdout: TextIO | None = None, executor: Executor | None = None
) -> int:
    out = stdout or sys.stdout
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level, json=True, stream=sys.stderr)
    try:
        taskfile = load_taskfile(args.file)
        check_acyclic(taskfile)
        root = args.file.resolve().parent
        if args.command == "list":
            for name, task in sorted(taskfile.tasks.items()):
                default = " (default)" if name == taskfile.default else ""
                deps = f"  [needs: {', '.join(task.deps)}]" if task.deps else ""
                print(f"{name}{default}: {task.description}{deps}".rstrip(), file=out)
            return 0
        if args.command == "graph":
            targets = args.targets or (
                [taskfile.default] if taskfile.default else sorted(taskfile.tasks)
            )
            for number, name in enumerate(execution_order(taskfile, targets), start=1):
                print(f"{number}. {name}", file=out)
            return 0
        runner = Runner(
            taskfile,
            root,
            executor=executor,
            keep_going=args.keep_going,
            dry_run=args.dry_run,
            force=args.force,
        )
        report = runner.run(args.targets)
    except TaskfileError as err:
        print(f"error: {err.message}", file=out)
        return 2
    if args.json:
        payload = {
            "ok": report.ok,
            "tasks": [
                {
                    "name": r.name,
                    "status": str(r.status),
                    "attempts": r.attempts,
                    "detail": r.detail,
                }
                for r in report.results
            ],
        }
        print(json.dumps(payload, indent=2), file=out)
    else:
        print_report(report, out)
    return report.exit_code
