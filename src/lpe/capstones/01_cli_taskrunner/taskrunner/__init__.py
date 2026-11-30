"""taskrunner — the reference solution for capstone 01 (a small "make"-like task runner).

The public API below is the contract the capstone's tests use. If you build your own
implementation, provide these same names (see the capstone README).
"""

from .executor import CommandResult, Executor, SubprocessExecutor
from .freshness import is_up_to_date
from .graph import CycleError, execution_order
from .runner import Runner, RunReport, TaskResult, TaskStatus
from .taskfile import Task, TaskFile, TaskfileError, load_taskfile, parse_taskfile

__all__ = [
    "CommandResult",
    "CycleError",
    "Executor",
    "RunReport",
    "Runner",
    "SubprocessExecutor",
    "Task",
    "TaskFile",
    "TaskResult",
    "TaskStatus",
    "TaskfileError",
    "execution_order",
    "is_up_to_date",
    "load_taskfile",
    "parse_taskfile",
]
