# 03_testing — Testing with pytest

The fourth module in the learning path. You have been *running* tests since 00_basics;
now you learn to *write* good ones: readable, isolated, fast, and trustworthy. Every
lesson builds on the last, ending with test-driven development and coverage.

**In this module the tests are the lesson.** Each lesson is a pair:

| Lesson code (the thing under test) | Lesson tests (where the techniques are) |
|---|---|
| `src/lpe/modules/03_testing/src/<lesson>.py` | `tests/modules/03_testing/test_<lesson>.py` |

Open both side by side. The code file's header explains the ideas; the test file is
ordered top to bottom so you can read it like a tutorial.

## Goals

By the end of this module you should be able to:

- Write clear tests with `assert`, `pytest.raises`, and `pytest.approx` in Arrange/Act/Assert form.
- Remove duplicated setup with fixtures, including `yield` teardown and factory fixtures.
- Turn repetitive tests into parametrized tables, and pick boundary values deliberately.
- Choose the right test double (dummy, stub, fake, spy, mock) and use `unittest.mock` safely.
- Recognise code that is hard to test (hidden time, randomness, environment) and fix it.
- Practise red/green/refactor and read a coverage report, knowing what it does *not* tell you.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–02** | Functions, exceptions, classes, Protocols, and dependency injection (02_solid lesson 5) | earlier module READMEs |
| **Python 3.11+** | Matches the project's target | `python3 --version` |
| **pytest** | The test runner used throughout | `python -m pytest --version` |
| **pytest-cov + coverage** | Coverage reports in lesson 6 | `python -m pytest --version` lists `pytest-cov` under plugins |
| **httpx** | The "real" HTTP client in lesson 4 (never actually called in tests) | `python -c "import httpx"` |
| *Optional:* **hypothesis** | Property-based tests in lesson 3 (skipped if missing) | `pip install hypothesis` |

Everything except hypothesis is already in the project's dependencies. One-time setup from
the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/03_testing   # should end with "passed" (2 skipped, 1 xfailed)
```

## Lessons

| # | Lesson | Code under test | Techniques in the test file |
|---|---|---|---|
| 1 | [`pytest_basics.py`](src/pytest_basics.py) | `apply_discount`, `parse_money`, `split_bill` | test discovery, AAA, `assert`, test classes, `pytest.raises(match=)`, `pytest.approx` |
| 2 | [`fixtures_and_setup.py`](src/fixtures_and_setup.py) | `Library`, `load_books_csv` | fixtures, composition, factory fixtures, scope, `yield` teardown, parametrized fixtures, `tmp_path`, `capsys`, `monkeypatch` |
| 3 | [`parametrize_and_markers.py`](src/parametrize_and_markers.py) | `password_problems`, `letter_grade`, `is_leap_year` | `parametrize` + `ids`, boundary values, stacked parametrize, `pytest.param`, strict `xfail`, `skipif`, `importorskip`, custom `slow` marker |
| 4 | [`mocks_and_doubles.py`](src/mocks_and_doubles.py) | `WeatherService` (API + cache + alerts) | dummy, stub, fake, spy, `Mock(spec=)`, `side_effect`, `create_autospec`, patching `httpx` where it's used |
| 5 | [`testable_code.py`](src/testable_code.py) | BEFORE/AFTER: clock, dice, coupons | injecting values, providers, and seeded `Random`; config at the edge; why patching internals is a smell |
| 6 | [`tdd_and_coverage.py`](src/tdd_and_coverage.py) | Roman numerals | red/green/refactor in recorded steps, exhaustive round-trip test, `--cov`, branch coverage |

## The test doubles, at a glance (lesson 4)

| Double | What it is | Use it when |
|---|---|---|
| **Dummy** | Fills a parameter, never used | The code path under test doesn't touch that dependency |
| **Stub** | Returns canned answers | You need to steer the code down a path (success, error) |
| **Fake** | A real but lightweight implementation (in-memory DB/cache) | Many tests share the dependency and need realistic behaviour |
| **Spy** | Records calls for later asserts | You need to check *that* something was sent, and what |
| **Mock** | `unittest.mock` object with call assertions built in | Quick behaviour checks, or simulating sequences and errors |

Prefer the simplest double that works, and prefer checking **results** (state) over
checking **calls** (behaviour): call-checking tests break when you refactor.

## pytest command cheat sheet

```bash
python -m pytest tests/modules/03_testing              # run the module
python -m pytest path/to/test_file.py::test_name       # run one test
python -m pytest -k "fixture and not csv"              # select by name expression
python -m pytest -m "not slow"                         # select by marker
python -m pytest -v                                    # one line per test
python -m pytest -x                                    # stop at the first failure
python -m pytest --lf                                  # re-run only last failures
python -m pytest -s                                    # show print() output
python -m pytest -rxs                                  # explain skips and xfails
python -m pytest --setup-show                          # show fixture setup/teardown
python -m pytest --durations=5                         # the 5 slowest tests
python -m pytest --fixtures                            # list available fixtures
python -m pytest --cov=src/lpe/modules/03_testing/src --cov-branch --cov-report=term-missing
```

## How to study each lesson

1. **Read** the code file's header and skim its code (it's short on purpose).
2. **Read** the test file top to bottom; each section is numbered to match the header.
3. **Run** the tests verbosely and look at the names pytest prints:
   ```bash
   python -m pytest tests/modules/03_testing/test_fixtures_and_setup.py -v --setup-show
   ```
4. **Break things on purpose.** Change one line of lesson code and see which tests fail
   and how pytest explains it. Learning to read failures is half the skill.
5. **Exercise**: do the "Try it yourself" tasks in the code file's header.
6. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): test a shopping-cart service

Create `src/cart_kata.py` and `tests/modules/03_testing/test_cart_kata.py`, writing
**each test before the code** that makes it pass:

1. **Basics**: `Cart.add(sku, price, qty)` and `Cart.total()`; use `pytest.approx`.
   Adding `qty <= 0` raises `ValueError` (test the message with `match=`).
2. **Fixtures**: a `cart` fixture and a `make_item` factory fixture.
3. **Parametrize**: a discount table `[(0, 0), (99.99, 0), (100, 10), (500, 15)]` covering
   every boundary.
4. **Doubles**: `Cart.checkout(payment_gateway)` charges the total; test it with a stub
   that declines, and a spy that records the amount.
5. **Testable code**: a "happy hour" discount that depends on the time; inject a clock.
6. **Coverage**: reach 100% branch coverage on `cart_kata.py`, then write down one bug
   your tests would still miss.

## Notes and common pitfalls

- **Tests must not depend on each other or on order.** Each test sets up what it needs
  (fixtures make that cheap). If a test passes alone but fails in the suite, look for
  shared mutable state: module-level lists, global registries, `scope="module"` fixtures.
- **Patch where it's used, not where it's defined**: `monkeypatch.setattr(lesson.httpx, "get", ...)`
  patches the `httpx` the lesson looks up. See lesson 4.
- **Always use `spec`/`autospec` with mocks.** A bare `Mock()` accepts any attribute, so
  typos and API changes pass silently.
- **Don't mock what you don't own** (deep chains of third-party mocks). Wrap the third
  party in a small class of your own (like `HttpWeatherApi`) and double *that*.
- **xfail should be `strict=True`**, or a fixed bug will never remind you to remove it.
- **100% coverage ≠ correct.** Coverage shows what *ran*, not what was *checked*.
  `fail_under = 70` in `pyproject.toml` is a floor, not a goal.
- **Why load-by-path in tests?** The folder `03_testing` starts with a digit, so it is not
  importable. Each test file has the same small `load()` helper; read it once in lesson 1.

## Further reading

- [pytest documentation](https://docs.pytest.org/en/stable/): start with "How-to guides"
- Brian Okken, *Python Testing with pytest*, 2nd ed. (2022): the best book on pytest
- [unittest.mock](https://docs.python.org/3/library/unittest.mock.html) and [where to patch](https://docs.python.org/3/library/unittest.mock.html#where-to-patch)
- [Martin Fowler: Mocks Aren't Stubs](https://martinfowler.com/articles/mocksArentStubs.html)
- [Martin Fowler: The Practical Test Pyramid](https://martinfowler.com/articles/practical-test-pyramid.html)
- Kent Beck, *Test-Driven Development: By Example* (2002)
- [Hypothesis](https://hypothesis.readthedocs.io/): property-based testing
- [coverage.py](https://coverage.readthedocs.io/) and [pytest-cov](https://pytest-cov.readthedocs.io/)
- Next: [`04_pydantic_models`](../04_pydantic_models/README.md)
