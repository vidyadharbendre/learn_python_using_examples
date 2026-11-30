"""Milestone 3a: running one command.

``Executor`` is a port (module 12): the runner only needs "run this argv and tell me what
happened". ``SubprocessExecutor`` is the real adapter; tests pass a fake one.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class Executor(Protocol):
    def run(
        self, argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float | None
    ) -> CommandResult: ...


class SubprocessExecutor:
    def run(
        self, argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float | None
    ) -> CommandResult:
        try:
            completed = subprocess.run(  # no shell=True: arguments are never re-interpreted
                argv,
                cwd=cwd,
                env={**os.environ, **env},
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            return CommandResult(127, stderr=f"command not found: {argv[0]}")
        except subprocess.TimeoutExpired as err:
            stdout = err.stdout.decode() if isinstance(err.stdout, bytes) else (err.stdout or "")
            return CommandResult(
                -1, stdout=stdout, stderr=f"timed out after {timeout}s", timed_out=True
            )
        return CommandResult(completed.returncode, completed.stdout, completed.stderr)
