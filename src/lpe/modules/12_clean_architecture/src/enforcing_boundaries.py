"""
Lesson 5 — Enforcing Boundaries: Checking the Dependency Rule Automatically
===========================================================================

Module 12_clean_architecture · Lesson 5 of 6 · Previous: adapters_and_composition.py · Next: clean_architecture_in_practice.py

Architecture decays one convenient import at a time: "I'll just call the SQLite
repository from the domain, this once". Code review misses it, and six months later the
"pure" domain needs a database to test. The fix is to make the rule **executable**: a
test that reads every module's imports and fails when one points the wrong way.

This lesson builds that checker with Python's ``ast`` module (which parses source code
without running it) and applies it to ``library_app/``. Tools like ``import-linter`` do
the same thing with a config file; after this lesson you'll know exactly what they check.

What you will learn
-------------------
- Parsing a file with ``ast.parse`` and walking its ``Import`` / ``ImportFrom`` nodes.
- Resolving **relative imports** (``from ..domain import Book`` inside
  ``library_app/adapters/memory.py`` means ``library_app.domain``).
- Declaring layers from the inside out, and the rule: *a module may import its own layer
  and layers further in, never layers further out*.
- An extra rule for the domain: **standard library only** (``sys.stdlib_module_names``),
  so no framework or database can creep into the business rules.
- Reporting violations with ``file:line`` and a readable reason, and running the check as
  a normal pytest test so CI enforces it on every commit.
- Printing the actual dependency graph, which is a great way to *see* an architecture.

Key concepts
------------
architecture fitness function · dependency rule · static analysis · abstract syntax tree ·
relative import resolution · layer contract · import-linter

Prerequisites
-------------
- Python 3.11 or newer (``sys.stdlib_module_names`` needs 3.10+). Lessons 1–4.
- Nothing to install: ``ast`` is in the standard library.

How to run
----------
::

    python src/lpe/modules/12_clean_architecture/src/enforcing_boundaries.py

How to test
-----------
::

    python -m pytest tests/modules/test_12_clean_architecture.py -k enforcing_boundaries

Try it yourself
---------------
1. Add a rule: nothing except ``bootstrap`` and entry points may import ``bootstrap``.
2. Add an "independence" contract: ``adapters.cli`` must not import ``adapters.sqlite``
   (a driving adapter shouldn't know about storage). Did ``library_app`` pass?
3. Install ``import-linter`` and express the same layers in its config
   (``[tool.importlinter]``). Compare its report with this checker's.

Further reading
---------------
- ast module:   https://docs.python.org/3/library/ast.html
- import-linter: https://import-linter.readthedocs.io/en/stable/
- Neal Ford et al., *Building Evolutionary Architectures* (fitness functions), O'Reilly 2017
- sys.stdlib_module_names: https://docs.python.org/3/library/sys.html#sys.stdlib_module_names
"""

from __future__ import annotations

import ast
import shutil
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent / "library_app"

# Inside first. A module may import its own layer and any layer BEFORE it in this list.
LAYERS: tuple[str, ...] = (
    "library_app.domain",
    "library_app.application",
    "library_app.adapters",
    "library_app.bootstrap",
)
STDLIB_ONLY = ("library_app.domain",)

# ======================================================================================
# Finding imports
# ======================================================================================


@dataclass(frozen=True)
class ImportRef:
    module: str  # the importing module, e.g. library_app.adapters.memory
    target: str  # the imported module, e.g. library_app.domain
    file: Path
    line: int


def module_name(package_dir: Path, file: Path) -> str:
    """library_app/adapters/memory.py -> library_app.adapters.memory"""
    parts = list(file.relative_to(package_dir.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve(module: str, is_package: bool, level: int, name: str | None) -> str:
    """Turn ``from ..domain import X`` into an absolute module name."""
    if level == 0:
        return name or ""
    base = module.split(".") if is_package else module.split(".")[:-1]  # the current package
    base = base[: len(base) - (level - 1)] if level > 1 else base
    return ".".join([*base, name] if name else base)


def find_imports(package_dir: Path) -> Iterator[ImportRef]:
    for file in sorted(package_dir.rglob("*.py")):
        module = module_name(package_dir, file)
        is_package = file.name == "__init__.py"
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield ImportRef(module, alias.name, file, node.lineno)
            elif isinstance(node, ast.ImportFrom):
                target = _resolve(module, is_package, node.level, node.module)
                if target != "__future__":
                    yield ImportRef(module, target, file, node.lineno)


# ======================================================================================
# Checking the rules
# ======================================================================================


@dataclass(frozen=True)
class Violation:
    ref: ImportRef
    reason: str

    def __str__(self) -> str:
        return f"{self.ref.file.name}:{self.ref.line}: {self.ref.module} imports {self.ref.target}: {self.reason}"


def layer_of(module: str, layers: Sequence[str]) -> int | None:
    for index, layer in enumerate(layers):
        if module == layer or module.startswith(layer + "."):
            return index
    return None


def check(
    package_dir: Path = PACKAGE_DIR,
    layers: Sequence[str] = LAYERS,
    stdlib_only: Sequence[str] = STDLIB_ONLY,
) -> list[Violation]:
    root_package = package_dir.name
    violations = []
    for ref in find_imports(package_dir):
        source, target = layer_of(ref.module, layers), layer_of(ref.target, layers)
        if source is not None and target is not None and target > source:
            violations.append(
                Violation(
                    ref, f"{layers[source]} must not depend on the outer layer {layers[target]}"
                )
            )
        if source is not None and layers[source] in stdlib_only:
            top = ref.target.split(".")[0]
            if top != root_package and top not in sys.stdlib_module_names:
                violations.append(Violation(ref, "the domain may only import the standard library"))
            if top == "sqlite3" or top in {"http", "urllib", "socket"}:
                violations.append(Violation(ref, "the domain must not do I/O"))
    return violations


def dependency_graph(package_dir: Path = PACKAGE_DIR) -> dict[str, set[str]]:
    """Internal dependencies only: module -> the package modules it imports."""
    root = package_dir.name
    graph: dict[str, set[str]] = {}
    for ref in find_imports(package_dir):
        graph.setdefault(ref.module, set())
        if ref.target.split(".")[0] == root:
            graph[ref.module].add(ref.target)
    return graph


def main() -> None:
    print("— dependency graph of library_app (internal imports only) —")
    for module, targets in sorted(dependency_graph().items()):
        print(f"  {module:36} -> {', '.join(sorted(targets)) or '(nothing)'}")

    violations = check()
    print(f"\n— checking the layer rules: {len(violations)} violation(s) —")
    for v in violations:
        print("  ", v)

    print("\n— now break the rules in a copy of the package —")
    with tempfile.TemporaryDirectory() as tmp:
        broken = Path(tmp) / "library_app"
        shutil.copytree(PACKAGE_DIR, broken, ignore=shutil.ignore_patterns("__pycache__"))
        domain = broken / "domain.py"
        domain.write_text(
            domain.read_text(encoding="utf-8")
            + "\n\nimport sqlite3  # 'just this once'\nfrom .adapters.sqlite import SqliteUnitOfWork\nimport requests\n",
            encoding="utf-8",
        )
        application = broken / "application.py"
        application.write_text(
            application.read_text(encoding="utf-8") + "\nfrom .bootstrap import build\n",
            encoding="utf-8",
        )
        for v in check(broken):
            print("  ", v)


if __name__ == "__main__":
    main()
