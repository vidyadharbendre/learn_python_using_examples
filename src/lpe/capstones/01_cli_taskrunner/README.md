# Capstone 01 — `taskrunner`: a Small "make" for Python Projects

**Build a command-line task runner.** Tasks live in a `tasks.toml` file; each has a
command, dependencies, and optionally inputs and outputs. `taskrunner run test` runs
`test` and everything it depends on, in the right order, retries flaky tasks, skips
tasks whose outputs are already up to date, and reports exactly what happened.

```toml
default = "test"

[tasks.lint]
cmd = "{python} -m ruff check src"

[tasks.test]
cmd = ["{python}", "-m", "pytest", "-q"]
deps = ["lint"]
retries = 1
timeout = 300
```

```
$ taskrunner run
[ok  ] lint
[ok  ] test (2 attempts)
OK: 2 ok
```

## How capstones work

Each capstone has three parts:

| Part | Where | What it's for |
|---|---|---|
| **This spec** | `README.md` | requirements, milestones, and acceptance criteria |
| **Tests** | `tests/capstones/test_01_cli_taskrunner.py` | the acceptance criteria as code, grouped by milestone (`test_m1_...` to `test_m5_...`) |
| **A reference solution** | `taskrunner/` (this folder) | one way to pass every test. Read it *after* building your own |

**To build your own:** create a folder anywhere, for example `~/capstones/01/taskrunner/`,
with a package that provides the [public API](#public-api) below. Then run the same
tests against it:

```bash
LPE_CAPSTONE_01_DIR=~/capstones/01 python -m pytest tests/capstones/test_01_cli_taskrunner.py -k m1 -v
```

`LPE_CAPSTONE_01_DIR` is the folder *containing* your `taskrunner/` package. Without it,
the tests run against the reference solution. Work milestone by milestone (`-k m1`,
`-k m2`, ...); each one builds on the previous.

## Skills used

| From module | You'll use |
|---|---|
| 00 basics, 03 testing | `pathlib`, generators, pytest, fakes |
| 02 SOLID, 12 clean architecture | an `Executor` port with a real and a fake adapter |
| 04 pydantic | validating the task file into typed models |
| 05 patterns, 07 resilience | retries with back-off (`lpe.common.retry`) |
| 09 ingestion | an `argparse` CLI with meaningful exit codes |
| 11 observability | structured logs on stderr (`lpe.common.logging`) |
| `lpe.common` | `errors`, `retry`, `time`, `logging` |

## Requirements

### Milestone 1 — the task file (`-k m1`)

- `load_taskfile(path)` reads TOML (use the standard-library `tomllib`) and
  `parse_taskfile(text)` parses a string. Both return a `TaskFile`.
- `TaskFile.tasks` maps task names to `Task` objects. A task has: `name`, `cmd` (a list of
  strings; a *string* in the file is split like a shell would, with `shlex.split`),
  `description=""`, `deps=[]`, `inputs=[]`, `outputs=[]`, `env={}`, `timeout=None`
  (seconds, > 0), and `retries=0` (0–5).
- `TaskFile` also has `default` (a task name, optional) and `vars` (a table of strings).
- Task names match `^[a-z][a-z0-9_-]*$`. Unknown keys are errors (typos must not be ignored).
- `TaskFile.expand(task, root)` returns the command with `{name}` variables replaced:
  the file's `vars`, plus `{python}` (the current interpreter) and `{root}`.
- **Every problem raises `TaskfileError`** (a subclass of `lpe.common.errors.ValidationFailed`)
  with a message that names the problem: invalid TOML, a missing file, no tasks, an
  unknown dependency, an unknown `default`, an undefined variable.

### Milestone 2 — the dependency graph (`-k m2`)

- `execution_order(taskfile, targets)` returns the names to run: every target and all of
  its dependencies, each task **after** its dependencies, each task **once**.
- The order is **deterministic**: dependencies are visited in the order they're listed,
  and targets in the order given.
- An unknown target raises `TaskfileError`.
- A cycle raises `CycleError` (a `TaskfileError`) whose message shows the loop, e.g.
  `dependency cycle: a -> b -> c -> a`, and whose `.cycle` attribute is that list.

### Milestone 3 — running tasks (`-k m3`)

- `CommandResult(returncode, stdout="", stderr="", timed_out=False)`, with `.ok`.
- `SubprocessExecutor().run(argv, *, cwd, env, timeout)` runs a command **without a
  shell** and returns a `CommandResult`: exit code 127 if the program doesn't exist, and
  `timed_out=True` if it took longer than `timeout`.
- `Runner(taskfile, root, *, executor=..., keep_going=False, dry_run=False, force=False,
  retry_delay=0.5, sleep=time.sleep)` and `runner.run(targets) -> RunReport`.
  With no targets, it runs the file's `default` (and raises `TaskfileError` if there's none).
- Each task is run with `cwd=root`, its own `env`, and its `timeout`. A failed task is
  retried `retries` times, waiting with `sleep` between attempts.
- `RunReport.results` is a list of `TaskResult(name, status, attempts, ...)` in execution
  order; `RunReport.ok` and `RunReport.exit_code` (0 or 1). Statuses (`TaskStatus`):
  `ok`, `failed`, `up_to_date`, `blocked` (a dependency failed), `not_run` (stopped after a
  failure), `dry_run`.
- **Fail fast** by default: after a failure, the remaining tasks are `not_run`.
  With `keep_going=True`, independent tasks still run; tasks that depend on a failed one
  are `blocked`.
- `dry_run=True` executes nothing and reports every task as `dry_run`.

### Milestone 4 — skipping up-to-date work (`-k m4`)

- `is_up_to_date(task, root)` is `True` when the task declares `outputs`, each output glob
  matches at least one file, and no input file is newer than the oldest output.
  A task without `outputs` is never up to date.
- The runner reports up-to-date tasks as `up_to_date` without running them, unless `force=True`.

### Milestone 5 — the command line (`-k m5`)

- `taskrunner.cli.main(argv, *, stdout=None, executor=None) -> int` implements:
  `[-f FILE] list`, `[-f FILE] graph [TARGET ...]`, and
  `[-f FILE] run [TARGET ...] [--dry-run] [--keep-going] [--force] [--json]`.
- `list` prints one line per task, sorted, marking the default and dependencies.
- `graph` prints the execution order, numbered: `1. build`.
- `run` prints one line per task and a summary; with `--json`, a JSON object
  `{"ok": ..., "tasks": [{"name", "status", "attempts", "detail"}]}`.
- **Exit codes**: `0` all ok, `1` a task failed, `2` a task-file problem (including a
  cycle anywhere in the file, even outside the targets).

## Public API

```python
# milestone 1
from taskrunner import Task, TaskFile, TaskfileError, load_taskfile, parse_taskfile

# milestone 2
from taskrunner import CycleError, execution_order

# milestone 3
from taskrunner import CommandResult, Executor, Runner, RunReport, SubprocessExecutor
from taskrunner import TaskResult, TaskStatus

# milestone 4
from taskrunner import is_up_to_date

# milestone 5
from taskrunner.cli import main
```

## Try the reference solution

```bash
C=src/lpe/capstones/01_cli_taskrunner
python $C/taskrunner_cli.py -f $C/example/tasks.toml list
python $C/taskrunner_cli.py -f $C/example/tasks.toml run --dry-run
python $C/taskrunner_cli.py -f $C/example/tasks.toml run      # run it twice: "build" is skipped
python $C/taskrunner_cli.py -f $C/example/tasks.toml run clean
python -m pytest tests/capstones/test_01_cli_taskrunner.py -v
```

## Stretch goals (not tested)

1. **Parallelism**: run independent tasks concurrently (`--jobs 4`), with a thread pool or
   `asyncio.create_subprocess_exec` (module 06). Keep the output readable.
2. **Watch mode**: re-run a target when any of its inputs change.
3. **Content hashes instead of mtimes** (module 09): skip a task when its inputs' *contents*
   haven't changed, even if a file was touched.
4. **Task arguments**: `taskrunner run test -- -k slow` passes extra arguments to the command.
5. Make it installable: a `[project.scripts]` entry point so `taskrunner` is a real command.

## Design notes (read after building yours)

- **Commands run without a shell.** `subprocess.run(argv)` with a list can't be tricked by
  a filename containing `; rm -rf ~`, and works the same on every OS. The price: no pipes
  or `&&`. If you need them, run `["sh", "-c", "..."]` explicitly.
- **`Executor` is a port.** The runner never imports `subprocess`; tests pass a fake that
  records calls and returns scripted results, so most tests take microseconds.
- **Retries reuse `lpe.common.retry`.** A failed command raises a *retryable* error, so the
  shared policy (attempts, back-off) applies; `sleep` is injected so tests don't wait.
- **Validation happens once, at the edge.** After `load_taskfile`, the rest of the code
  works with typed, validated `Task` objects (module 04: "parse, don't validate").
