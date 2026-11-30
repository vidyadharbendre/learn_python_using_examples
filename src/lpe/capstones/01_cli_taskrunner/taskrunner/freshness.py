"""Milestone 4: skipping work that is already done (like ``make``).

A task is **up to date** when it declares outputs, every output pattern matches at least
one existing file, and the newest input is not newer than the oldest output. A task
without outputs is never up to date: there's nothing to compare against.
"""

from __future__ import annotations

from pathlib import Path

from .taskfile import Task


def _matches(root: Path, patterns: list[str]) -> list[list[Path]]:
    return [sorted(p for p in root.glob(pattern) if p.is_file()) for pattern in patterns]


def is_up_to_date(task: Task, root: Path) -> bool:
    if not task.outputs:
        return False
    output_groups = _matches(root, task.outputs)
    if any(not group for group in output_groups):
        return False  # an output is missing
    oldest_output = min(p.stat().st_mtime for group in output_groups for p in group)
    inputs = [p for group in _matches(root, task.inputs) for p in group]
    if not inputs:
        return True  # outputs exist and there is nothing they depend on
    newest_input = max(p.stat().st_mtime for p in inputs)
    return newest_input <= oldest_output
