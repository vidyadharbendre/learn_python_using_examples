"""Milestone 1: reading and validating ``tasks.toml``.

A task file looks like this::

    default = "test"

    [vars]
    src = "src"

    [tasks.lint]
    cmd = "{python} -m ruff check {src}"
    description = "Static checks"

    [tasks.test]
    cmd = ["{python}", "-m", "pytest", "-q"]
    deps = ["lint"]
    retries = 1
    timeout = 300

Variables in ``{braces}`` are replaced in commands: your ``[vars]``, plus the built-ins
``{python}`` (the current interpreter) and ``{root}`` (the folder holding the task file).
"""

from __future__ import annotations

import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lpe.common.errors import ValidationFailed

TASK_NAME = r"^[a-z][a-z0-9_-]*$"


class TaskfileError(ValidationFailed):
    """The task file is missing, not valid TOML, or describes an impossible set of tasks."""


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=TASK_NAME)
    cmd: list[str] = Field(min_length=1)
    description: str = ""
    deps: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)  # glob patterns, relative to the root
    outputs: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    timeout: float | None = Field(default=None, gt=0)
    retries: int = Field(default=0, ge=0, le=5)

    @field_validator("cmd", mode="before")
    @classmethod
    def split_string_commands(cls, value: Any) -> Any:
        """``"python -m pytest -q"`` -> ``["python", "-m", "pytest", "-q"]``. Commands run
        WITHOUT a shell, so there's no shell injection, and no pipes or ``&&`` either."""
        return shlex.split(value) if isinstance(value, str) else value


class TaskFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tasks: dict[str, Task]
    default: str | None = None
    vars: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def references_exist(self) -> TaskFile:
        if not self.tasks:
            raise ValueError("define at least one [tasks.<name>] table")
        for task in self.tasks.values():
            missing = [d for d in task.deps if d not in self.tasks]
            if missing:
                raise ValueError(
                    f"task {task.name!r} depends on unknown task(s): {', '.join(missing)}"
                )
        if self.default is not None and self.default not in self.tasks:
            raise ValueError(f"default task {self.default!r} is not defined")
        return self

    def expand(self, task: Task, root: Path) -> list[str]:
        """The command with variables substituted."""
        variables = {"python": sys.executable, "root": str(root), **self.vars}
        try:
            return [part.format_map(variables) for part in task.cmd]
        except KeyError as err:
            raise TaskfileError(f"task {task.name!r} uses an undefined variable {err}") from err


def parse_taskfile(text: str, source: str = "tasks.toml") -> TaskFile:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise TaskfileError(f"{source}: not valid TOML: {err}") from err
    tables = raw.get("tasks", {})
    if not isinstance(tables, dict):
        raise TaskfileError(f"{source}: 'tasks' must be a table")
    raw["tasks"] = {
        name: {"name": name, **body} for name, body in tables.items() if isinstance(body, dict)
    }
    try:
        return TaskFile.model_validate(raw)
    except ValidationError as err:
        problems = []
        for e in err.errors():
            where = ".".join(str(p) for p in e["loc"])
            problems.append(
                f"{where}: {e['msg']}" if where else e["msg"].removeprefix("Value error, ")
            )
        raise TaskfileError(f"{source}: " + "; ".join(problems)) from err


def load_taskfile(path: Path) -> TaskFile:
    if not path.is_file():
        raise TaskfileError(f"no task file at {path}")
    return parse_taskfile(path.read_text(encoding="utf-8"), source=path.name)
