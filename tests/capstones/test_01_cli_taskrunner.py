"""Acceptance tests for capstone 01, ``taskrunner``.

These tests ARE the spec (src/lpe/capstones/01_cli_taskrunner/README.md). They use only
the public API, so they run against any implementation:

    # the reference solution (default):
    python -m pytest tests/capstones/test_01_cli_taskrunner.py
    # your own: LPE_CAPSTONE_01_DIR is the folder that CONTAINS your taskrunner/ package
    LPE_CAPSTONE_01_DIR=~/capstones/01 python -m pytest tests/capstones/test_01_cli_taskrunner.py -k m1

Tests are grouped by milestone: run ``-k m1``, then ``-k m2``, and so on.
"""

from __future__ import annotations

import importlib
import io
import json
import os
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import structlog

CAPSTONE_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "lpe" / "capstones" / "01_cli_taskrunner"
)
SOLUTION_DIR = Path(os.environ.get("LPE_CAPSTONE_01_DIR", CAPSTONE_DIR)).expanduser().resolve()
sys.path.insert(0, str(SOLUTION_DIR))

try:
    tr: Any = importlib.import_module("taskrunner")
except ModuleNotFoundError as err:
    raise ModuleNotFoundError(
        f"no taskrunner package found in {SOLUTION_DIR}. Set LPE_CAPSTONE_01_DIR to the folder "
        "that CONTAINS your taskrunner/ package (or unset it to test the reference solution)."
    ) from err


def cli() -> Any:
    """Imported on demand, so milestones 1-4 can be tested before cli.py exists."""
    return importlib.import_module("taskrunner.cli")


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    yield
    structlog.reset_defaults()  # the CLI configures logging globally


def taskfile(text: str) -> Any:
    return tr.parse_taskfile(text)


@dataclass
class FakeExecutor:
    """Records every command; ``script`` maps a task's first argument to its results."""

    script: dict[str, list[Any]] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def run(self, argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float | None) -> Any:
        self.calls.append({"argv": argv, "cwd": cwd, "env": env, "timeout": timeout})
        results = self.script.get(argv[0], [])
        attempt = sum(1 for c in self.calls if c["argv"][0] == argv[0]) - 1
        return results[min(attempt, len(results) - 1)] if results else tr.CommandResult(0)

    def ran(self) -> list[str]:
        return [c["argv"][0] for c in self.calls]


def ok() -> Any:
    return tr.CommandResult(0)


def fail() -> Any:
    return tr.CommandResult(1, stderr="boom")


PIPELINE = """
default = "deploy"
[tasks.lint]
cmd = "lint"
[tasks.test]
cmd = "test"
deps = ["lint"]
[tasks.docs]
cmd = "docs"
[tasks.package]
cmd = "package"
deps = ["test", "docs"]
[tasks.deploy]
cmd = "deploy"
deps = ["package"]
"""


# --- milestone 1: the task file ---------------------------------------------------------


def test_m1_parses_tasks_with_defaults() -> None:
    tf = taskfile(
        """
        default = "test"
        [vars]
        src = "src"
        [tasks.lint]
        cmd = "ruff check {src} --fix"
        description = "Static checks"
        [tasks.test]
        cmd = ["pytest", "-q", "-k", "not slow"]
        deps = ["lint"]
        env = { CI = "1" }
        timeout = 30
        retries = 2
        """
    )
    assert isinstance(tf, tr.TaskFile)
    assert set(tf.tasks) == {"lint", "test"} and tf.default == "test" and tf.vars == {"src": "src"}
    lint, test = tf.tasks["lint"], tf.tasks["test"]
    assert lint.cmd == ["ruff", "check", "{src}", "--fix"]  # a string is split like a shell would
    assert (lint.name, lint.description, lint.deps, lint.retries, lint.timeout) == (
        "lint",
        "Static checks",
        [],
        0,
        None,
    )
    assert test.cmd == ["pytest", "-q", "-k", "not slow"]
    assert (test.deps, test.env, test.timeout, test.retries) == (["lint"], {"CI": "1"}, 30, 2)
    assert (test.inputs, test.outputs) == ([], [])


def test_m1_expands_variables(tmp_path: Path) -> None:
    tf = taskfile(
        '[vars]\nout = "dist"\n[tasks.build]\ncmd = ["{python}", "-c", "print(1)", "{root}/{out}"]\n'
    )
    assert tf.expand(tf.tasks["build"], tmp_path) == [
        sys.executable,
        "-c",
        "print(1)",
        f"{tmp_path}/dist",
    ]
    bad = taskfile('[tasks.x]\ncmd = "echo {nope}"\n')
    with pytest.raises(tr.TaskfileError, match="nope"):
        bad.expand(bad.tasks["x"], tmp_path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[tasks.a\ncmd = 'x'", "TOML"),
        ("", "at least one"),
        ('[tasks.a]\ncmd = "x"\ndeps = ["ghost"]\n', "ghost"),
        ('default = "ghost"\n[tasks.a]\ncmd = "x"\n', "ghost"),
        ('[tasks.a]\ncmd = "x"\ncomand = "typo"\n', "comand"),
        ('[tasks.Bad_Name]\ncmd = "x"\n', "name"),
        ('[tasks.a]\ncmd = "x"\nretries = 9\n', "retries"),
        ('[tasks.a]\ncmd = "x"\ntimeout = 0\n', "timeout"),
        ("[tasks.a]\ncmd = []\n", "cmd"),
    ],
)
def test_m1_problems_raise_taskfile_error(text: str, message: str) -> None:
    with pytest.raises(tr.TaskfileError, match=message):
        taskfile(text)


def test_m1_load_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "tasks.toml"
    path.write_text('[tasks.a]\ncmd = "x"\n')
    assert set(tr.load_taskfile(path).tasks) == {"a"}
    with pytest.raises(tr.TaskfileError, match="no task file"):
        tr.load_taskfile(tmp_path / "missing.toml")


def test_m1_taskfile_error_is_a_validation_failure() -> None:
    from lpe.common.errors import ValidationFailed

    assert issubclass(tr.TaskfileError, ValidationFailed)


# --- milestone 2: the dependency graph --------------------------------------------------


def test_m2_dependencies_come_first_and_each_task_once() -> None:
    order = tr.execution_order(taskfile(PIPELINE), ["deploy"])
    assert order == ["lint", "test", "docs", "package", "deploy"]  # deps in listed order


def test_m2_only_what_the_targets_need() -> None:
    tf = taskfile(PIPELINE)
    assert tr.execution_order(tf, ["test"]) == ["lint", "test"]
    assert tr.execution_order(tf, ["docs", "test"]) == ["docs", "lint", "test"]
    assert tr.execution_order(tf, ["test", "lint", "test"]) == ["lint", "test"]


def test_m2_order_is_deterministic() -> None:
    orders = {tuple(tr.execution_order(taskfile(PIPELINE), ["deploy"])) for _ in range(20)}
    assert len(orders) == 1


def test_m2_unknown_target() -> None:
    with pytest.raises(tr.TaskfileError, match="nope"):
        tr.execution_order(taskfile(PIPELINE), ["nope"])


@pytest.mark.parametrize(
    ("deps", "target", "cycle"),
    [
        ({"a": ["b"], "b": ["c"], "c": ["a"]}, "a", ["a", "b", "c", "a"]),
        ({"a": ["a"]}, "a", ["a", "a"]),
        ({"top": ["a"], "a": ["b"], "b": ["a"]}, "top", ["a", "b", "a"]),
    ],
)
def test_m2_cycles_name_the_loop(deps: dict[str, list[str]], target: str, cycle: list[str]) -> None:
    text = "".join(
        f'[tasks.{name}]\ncmd = "x"\ndeps = {json.dumps(d)}\n' for name, d in deps.items()
    )
    with pytest.raises(tr.CycleError) as excinfo:
        tr.execution_order(taskfile(text), [target])
    assert excinfo.value.cycle == cycle
    assert " -> ".join(cycle) in str(excinfo.value)
    assert isinstance(excinfo.value, tr.TaskfileError)


# --- milestone 3: running tasks ---------------------------------------------------------


def run(text: str, targets: list[str], executor: Any, tmp_path: Path, **options: Any) -> Any:
    options.setdefault("sleep", lambda _seconds: None)  # never really wait in tests
    return tr.Runner(taskfile(text), tmp_path, executor=executor, **options).run(targets)


def statuses(report: Any) -> dict[str, str]:
    return {r.name: str(r.status) for r in report.results}


def test_m3_runs_in_order_with_cwd_env_and_timeout(tmp_path: Path) -> None:
    fake = FakeExecutor()
    text = PIPELINE.replace(
        '[tasks.test]\ncmd = "test"', '[tasks.test]\ncmd = "test"\nenv = { CI = "1" }\ntimeout = 5'
    )
    report = run(text, [], fake, tmp_path)  # no targets: the default
    assert fake.ran() == ["lint", "test", "docs", "package", "deploy"]
    test_call = fake.calls[1]
    assert (test_call["cwd"], test_call["env"], test_call["timeout"]) == (tmp_path, {"CI": "1"}, 5)
    assert report.ok and report.exit_code == 0
    assert [r.name for r in report.results] == fake.ran()
    assert all(r.status == tr.TaskStatus.OK and r.attempts == 1 for r in report.results)


def test_m3_fail_fast_stops_after_the_first_failure(tmp_path: Path) -> None:
    fake = FakeExecutor({"test": [fail()]})
    report = run(PIPELINE, ["deploy"], fake, tmp_path)
    assert fake.ran() == ["lint", "test"]
    assert statuses(report) == {
        "lint": "ok",
        "test": "failed",
        "docs": "not_run",
        "package": "not_run",
        "deploy": "not_run",
    }
    assert (report.ok, report.exit_code) == (False, 1)
    assert "boom" in report.results[1].detail  # the failure's stderr is reported


def test_m3_keep_going_runs_independent_tasks(tmp_path: Path) -> None:
    fake = FakeExecutor({"test": [fail()]})
    report = run(PIPELINE, ["deploy"], fake, tmp_path, keep_going=True)
    assert fake.ran() == ["lint", "test", "docs"]  # docs doesn't need test
    assert statuses(report) == {
        "lint": "ok",
        "test": "failed",
        "docs": "ok",
        "package": "blocked",
        "deploy": "blocked",
    }
    assert report.exit_code == 1


def test_m3_retries_with_sleeps_between_attempts(tmp_path: Path) -> None:
    fake = FakeExecutor({"flaky": [fail(), fail(), ok()]})
    sleeps: list[float] = []
    text = '[tasks.flaky]\ncmd = "flaky"\nretries = 2\n'
    report = run(text, ["flaky"], fake, tmp_path, retry_delay=0.5, sleep=sleeps.append)
    [result] = report.results
    assert (str(result.status), result.attempts, len(fake.calls)) == ("ok", 3, 3)
    assert sleeps == [0.5, 1.0]  # exponential back-off


def test_m3_gives_up_after_the_last_retry(tmp_path: Path) -> None:
    fake = FakeExecutor({"flaky": [fail()]})
    report = run('[tasks.flaky]\ncmd = "flaky"\nretries = 1\n', ["flaky"], fake, tmp_path)
    assert (str(report.results[0].status), report.results[0].attempts) == ("failed", 2)


def test_m3_timeouts_are_failures(tmp_path: Path) -> None:
    fake = FakeExecutor({"slow": [tr.CommandResult(-1, timed_out=True)]})
    report = run('[tasks.slow]\ncmd = "slow"\n', ["slow"], fake, tmp_path)
    assert str(report.results[0].status) == "failed"


def test_m3_dry_run_executes_nothing(tmp_path: Path) -> None:
    fake = FakeExecutor()
    report = run(PIPELINE, ["deploy"], fake, tmp_path, dry_run=True)
    assert fake.calls == []
    assert set(statuses(report).values()) == {"dry_run"} and report.ok


def test_m3_no_target_and_no_default(tmp_path: Path) -> None:
    with pytest.raises(tr.TaskfileError, match="default"):
        run('[tasks.a]\ncmd = "a"\n', [], FakeExecutor(), tmp_path)


def test_m3_subprocess_executor(tmp_path: Path) -> None:
    executor = tr.SubprocessExecutor()
    good = executor.run(
        [sys.executable, "-c", "import os; print(os.environ['GREETING'])"],
        cwd=tmp_path,
        env={"GREETING": "hi"},
        timeout=10,
    )
    assert (good.ok, good.returncode, good.stdout.strip()) == (True, 0, "hi")
    bad = executor.run(
        [sys.executable, "-c", "import sys; sys.exit(3)"], cwd=tmp_path, env={}, timeout=10
    )
    assert (bad.ok, bad.returncode) == (False, 3)
    missing = executor.run(["definitely-not-a-real-program-xyz"], cwd=tmp_path, env={}, timeout=10)
    assert missing.returncode == 127 and not missing.ok
    slow = executor.run(
        [sys.executable, "-c", "import time; time.sleep(10)"], cwd=tmp_path, env={}, timeout=0.3
    )
    assert slow.timed_out and not slow.ok


def test_m3_subprocess_executor_uses_no_shell(tmp_path: Path) -> None:
    executor = tr.SubprocessExecutor()
    result = executor.run(
        [sys.executable, "-c", "import sys; print(sys.argv[1])", "$HOME; echo hacked"],
        cwd=tmp_path,
        env={},
        timeout=10,
    )
    assert result.stdout.strip() == "$HOME; echo hacked"  # passed through literally


# --- milestone 4: skipping up-to-date work ---------------------------------------------

FRESH = '[tasks.build]\ncmd = "build"\ninputs = ["src/*.txt"]\noutputs = ["out/result.txt"]\n'


def touch(path: Path, mtime: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    os.utime(path, (mtime, mtime))


def test_m4_up_to_date_rules(tmp_path: Path) -> None:
    task = taskfile(FRESH).tasks["build"]
    touch(tmp_path / "src" / "a.txt", 1000)
    assert not tr.is_up_to_date(task, tmp_path)  # output missing
    touch(tmp_path / "out" / "result.txt", 2000)
    assert tr.is_up_to_date(task, tmp_path)  # output newer than inputs
    touch(tmp_path / "src" / "b.txt", 3000)
    assert not tr.is_up_to_date(task, tmp_path)  # a newer input appeared
    no_outputs = taskfile('[tasks.t]\ncmd = "t"\ninputs = ["src/*.txt"]\n').tasks["t"]
    assert not tr.is_up_to_date(no_outputs, tmp_path)


def test_m4_outputs_without_inputs_are_up_to_date_once_they_exist(tmp_path: Path) -> None:
    task = taskfile('[tasks.t]\ncmd = "t"\noutputs = ["done.flag"]\n').tasks["t"]
    assert not tr.is_up_to_date(task, tmp_path)
    touch(tmp_path / "done.flag", 1000)
    assert tr.is_up_to_date(task, tmp_path)


def test_m4_runner_skips_unless_forced(tmp_path: Path) -> None:
    touch(tmp_path / "src" / "a.txt", 1000)
    touch(tmp_path / "out" / "result.txt", 2000)
    fake = FakeExecutor()
    assert statuses(run(FRESH, ["build"], fake, tmp_path)) == {"build": "up_to_date"}
    assert fake.calls == []
    assert statuses(run(FRESH, ["build"], fake, tmp_path, force=True)) == {"build": "ok"}
    assert len(fake.calls) == 1


# --- milestone 5: the command line ------------------------------------------------------


def write_tasks(tmp_path: Path, text: str = PIPELINE) -> Path:
    path = tmp_path / "tasks.toml"
    path.write_text(text)
    return path


def call(argv: list[str], executor: Any = None) -> tuple[int, str]:
    out = io.StringIO()
    code = cli().main(argv, stdout=out, executor=executor)
    return code, out.getvalue()


def test_m5_list_and_graph(tmp_path: Path) -> None:
    path = write_tasks(tmp_path)
    code, output = call(["-f", str(path), "list"])
    lines = output.strip().splitlines()
    assert code == 0 and [line.split(":")[0].split(" ")[0] for line in lines] == [
        "deploy",
        "docs",
        "lint",
        "package",
        "test",
    ]
    assert "(default)" in lines[0] and "package" in lines[0]
    code, output = call(["-f", str(path), "graph", "test"])
    assert (code, output.strip().splitlines()) == (0, ["1. lint", "2. test"])


def test_m5_run_exit_codes(tmp_path: Path) -> None:
    path = write_tasks(tmp_path)
    assert call(["-f", str(path), "run"], FakeExecutor())[0] == 0
    code, output = call(["-f", str(path), "run", "test"], FakeExecutor({"test": [fail()]}))
    assert code == 1 and "test" in output
    assert call(["-f", str(tmp_path / "missing.toml"), "list"])[0] == 2
    assert call(["-f", str(path), "run", "nope"], FakeExecutor())[0] == 2


def test_m5_any_cycle_in_the_file_is_exit_2(tmp_path: Path) -> None:
    path = write_tasks(
        tmp_path,
        '[tasks.ok]\ncmd = "ok"\n[tasks.a]\ncmd = "a"\ndeps = ["b"]\n[tasks.b]\ncmd = "b"\ndeps = ["a"]\n',
    )
    code, output = call(["-f", str(path), "run", "ok"], FakeExecutor())
    assert code == 2 and "cycle" in output


def test_m5_json_report(tmp_path: Path) -> None:
    path = write_tasks(tmp_path)
    code, output = call(
        ["-f", str(path), "run", "deploy", "--keep-going", "--json"],
        FakeExecutor({"docs": [fail()]}),
    )
    report = json.loads(output)
    assert code == 1 and report["ok"] is False
    assert [(t["name"], t["status"]) for t in report["tasks"]] == [
        ("lint", "ok"),
        ("test", "ok"),
        ("docs", "failed"),
        ("package", "blocked"),
        ("deploy", "blocked"),
    ]
    assert {"name", "status", "attempts", "detail"} <= set(report["tasks"][0])


def test_m5_dry_run_prints_commands(tmp_path: Path) -> None:
    path = write_tasks(
        tmp_path, '[vars]\nname = "world"\n[tasks.hello]\ncmd = "echo hello {name}"\n'
    )
    fake = FakeExecutor()
    code, output = call(["-f", str(path), "run", "hello", "--dry-run"], fake)
    assert code == 0 and fake.calls == [] and "echo hello world" in output


def test_m5_end_to_end_with_real_commands(tmp_path: Path) -> None:
    """The example from the capstone folder, copied into a temp folder and run for real."""
    shutil.copytree(
        CAPSTONE_DIR / "example", tmp_path / "example", ignore=shutil.ignore_patterns("build")
    )
    path = tmp_path / "example" / "tasks.toml"
    code, output = call(["-f", str(path), "run"])
    assert code == 0, output
    assert (tmp_path / "example" / "build" / "data.txt").read_text().splitlines() == [
        "apple",
        "banana",
        "carrot",
    ]
    code, output = call(["-f", str(path), "run", "--json"])
    statuses_second_run = {t["name"]: t["status"] for t in json.loads(output)["tasks"]}
    assert statuses_second_run["build"] == "up_to_date"
