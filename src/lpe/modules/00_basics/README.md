# 00_basics — Python Foundations

The first module in the learning path. Eight short, runnable lessons cover the core language:
types, strings, data structures, control flow, functions, generators, errors, and files.
Every lesson is a typed, tested Python file you can read top to bottom, run, and change.

## Goals

By the end of this module you should be able to:

- Choose the right built-in type or data structure for a problem.
- Write functions with clear signatures (defaults, keyword-only args, type hints).
- Avoid the classic gotchas: float equality, mutable defaults, shadowing stdlib modules.
- Use comprehensions and generators to process data cleanly and lazily.
- Raise and handle exceptions deliberately, including custom error types.
- Read and write text and JSON files safely with `pathlib` and `with`.
- Run the tests, linter, and type checker on your own code.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Python 3.11+** | The repo targets 3.11 (`match` needs 3.10+) | `python3 --version` · install from [python.org](https://www.python.org/downloads/) or `brew install python@3.12` on macOS |
| **A virtual environment** | Keeps this project's packages separate from your system Python | `python3 -m venv .venv` then `source .venv/bin/activate` |
| **Dev tools** (pytest, ruff, mypy, pre-commit) | To run tests, lint, and type-check the lessons | `pip install -e ".[dev]"` from the repo root |
| **An editor** (optional) | Syntax highlighting, inline type errors | [VS Code](https://code.visualstudio.com/) + the [Python extension](https://marketplace.visualstudio.com/items?itemName=ms-python.python), or PyCharm |

**The lesson code uses only the standard library**: nothing extra to install to *run* it.
The dev tools are needed only for testing and checking.

One-time setup from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e ".[dev]"
python -m pytest tests/modules/test_00_basics.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header explaining what you will learn,
how to run and test it, exercises, and links to the official docs.

| # | Lesson | Topics |
|---|---|---|
| 1 | [`variables_and_types.py`](src/variables_and_types.py) | built-in types, truthiness, float comparison, `//` and `%`, `is` vs `==` |
| 2 | [`strings.py`](src/strings.py) | immutability, methods, slicing, f-strings and format specs |
| 3 | [`data_structures.py`](src/data_structures.py) | list, tuple, dict, set, `Counter`, unpacking, generics |
| 4 | [`control_flow.py`](src/control_flow.py) | if/elif, for/while, `enumerate`, for-else, `match` |
| 5 | [`functions.py`](src/functions.py) | defaults, keyword-only, `*args`/`**kwargs`, mutable default bug, closures |
| 6 | [`comprehensions_and_generators.py`](src/comprehensions_and_generators.py) | comprehensions, `yield`, lazy iteration |
| 7 | [`error_handling.py`](src/error_handling.py) | try/except/else/finally, custom exceptions, `raise ... from` |
| 8 | [`files_and_paths.py`](src/files_and_paths.py) | `pathlib`, `with`, encodings, JSON, temp dirs |

## How to study each lesson

1. **Read** the header docstring and the code.
2. **Predict** what the demo will print, then **run** it:
   ```bash
   python src/lpe/modules/00_basics/src/strings.py
   ```
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_00_basics.py -k strings
   ```
4. **Exercise**: do the "Try it yourself" tasks in the header and add a test for each.
5. **Check quality** before moving on:
   ```bash
   python -m ruff check . && python -m ruff format --check . && python -m mypy src
   ```

Tip: try ideas quickly in the interactive interpreter with `python`, or `python -i <file>`
to run a lesson and then stay inside it to experiment with its functions.

## Exercises (module level)

After all eight lessons, combine them in a new file `src/word_stats.py`:

1. Read a text file path from the command line (`sys.argv`).
2. Normalize whitespace, count word frequencies, and print the top 10 words.
3. Handle a missing file with a clear error message and exit code 1.
4. Save the results as JSON next to the input file.
5. Write tests for it using `tmp_path`, and make ruff and mypy pass.

## Notes and common pitfalls

- **Float equality**: never `==` floats; use `math.isclose`.
- **Mutable defaults**: `def f(x=[])` shares one list across calls; default to `None`.
- **Shadowing**: don't name your files `collections.py`, `json.py`, `random.py`, etc.
- **Bare except**: `except:` also catches Ctrl+C. Catch the specific exception.
- **Encodings**: always pass `encoding="utf-8"` when opening text files.
- **Why load-by-path in tests?** The folder name `00_basics` starts with a digit, so it
  is not a valid Python package name; the tests load each lesson from its file path.

## Further reading

- [The official Python Tutorial](https://docs.python.org/3/tutorial/): read sections 3–7 alongside this module.
- [Python Standard Library reference](https://docs.python.org/3/library/)
- [PEP 8: style guide](https://peps.python.org/pep-0008/) (ruff enforces most of it for you)
- [Real Python tutorials](https://realpython.com/): good second explanations of every topic here
- [pytest documentation](https://docs.pytest.org/en/stable/getting-started.html)
- [mypy cheat sheet](https://mypy.readthedocs.io/en/stable/cheat_sheet_py3.html)
