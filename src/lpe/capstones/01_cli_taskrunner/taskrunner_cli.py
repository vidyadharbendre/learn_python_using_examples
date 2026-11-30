"""Run the reference task runner from the command line.

    python src/lpe/capstones/01_cli_taskrunner/taskrunner_cli.py -f src/lpe/capstones/01_cli_taskrunner/example/tasks.toml list
    python src/lpe/capstones/01_cli_taskrunner/taskrunner_cli.py -f src/lpe/capstones/01_cli_taskrunner/example/tasks.toml run

(Running this file puts its folder on ``sys.path``, which is how ``import taskrunner`` works.)
"""

from __future__ import annotations

from taskrunner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
