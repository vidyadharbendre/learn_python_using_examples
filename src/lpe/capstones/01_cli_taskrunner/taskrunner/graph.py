"""Milestone 2: the dependency graph.

``execution_order`` returns the tasks needed for the targets, each after all of its
dependencies (a *topological order*), and is **deterministic**: the same file always
gives the same order. A cycle (``a`` needs ``b`` needs ``a``) is an error that names
the whole loop.
"""

from __future__ import annotations

from .taskfile import TaskFile, TaskfileError


class CycleError(TaskfileError):
    def __init__(self, cycle: list[str]) -> None:
        super().__init__(f"dependency cycle: {' -> '.join(cycle)}", details={"cycle": cycle})
        self.cycle = cycle


def execution_order(taskfile: TaskFile, targets: list[str]) -> list[str]:
    """Depth-first: visit dependencies (in the order they're listed) before the task itself."""
    unknown = [t for t in targets if t not in taskfile.tasks]
    if unknown:
        raise TaskfileError(
            f"unknown task(s): {', '.join(unknown)} (known: {', '.join(sorted(taskfile.tasks))})"
        )

    order: list[str] = []
    done: set[str] = set()
    path: list[str] = []  # the tasks currently being visited: a repeat means a cycle

    def visit(name: str) -> None:
        if name in done:
            return
        if name in path:
            raise CycleError([*path[path.index(name) :], name])
        path.append(name)
        for dep in taskfile.tasks[name].deps:
            visit(dep)
        path.pop()
        done.add(name)
        order.append(name)

    for target in targets:
        visit(target)
    return order


def check_acyclic(taskfile: TaskFile) -> None:
    """Validate the whole file, not only the tasks reachable from some target."""
    execution_order(taskfile, sorted(taskfile.tasks))
