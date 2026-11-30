# 06_asyncio_concurrency — Doing Many Things at Once

The seventh module in the learning path. Most real programs spend their time **waiting**:
for APIs, databases, and files. This module teaches you to overlap those waits with
`asyncio`, to keep concurrency under control (limits, timeouts, cancellation), and to
choose between async, threads, and processes for the job at hand.

```
sequential   [req 1 ████████][req 2 ████████][req 3 ████████]       3 x 0.1s = 0.3s
concurrent   [req 1 ████████]                                       ~0.1s: the waits
             [req 2 ████████]                                       overlap on ONE thread
             [req 3 ████████]
```

## Goals

By the end of this module you should be able to:

- Write and run coroutines with `async`/`await`, and explain what the event loop does.
- Run work concurrently with `gather` and `TaskGroup`, and handle failures with `except*`.
- Bound work with timeouts, cancel it cleanly, and never leak tasks.
- Limit concurrency with semaphores and queues, with backpressure and graceful shutdown.
- Use `async with`, `async for`, async generators, and async decorators.
- Choose **async vs threads vs processes** from whether code is I/O- or CPU-bound.
- Build a concurrent fetcher with limits, per-attempt timeouts, and smart retries.

## Which tool when?

| Your code spends its time... | Use | Lesson |
|---|---|---|
| waiting on I/O, with async libraries (`httpx`, `asyncpg`) | `asyncio` | 1–4, 6 |
| waiting on I/O, but the library is blocking (`requests`, many SDKs) | threads: `asyncio.to_thread`, `ThreadPoolExecutor` | 5 |
| computing in Python (parsing, math, image work) | processes: `ProcessPoolExecutor` | 5 |
| very little of either | plain sequential code: concurrency adds complexity, so earn it | — |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–05** | Functions and closures (00), exceptions (00), Protocols and DI (01–02), fakes (03), retry and observer (05) | earlier module READMEs |
| **Python 3.11+** | `asyncio.TaskGroup`, `asyncio.timeout`, `ExceptionGroup`/`except*` are all new in 3.11 | `python3 --version` |
| **pytest-asyncio** | Runs `async def test_...` functions; already configured with `asyncio_mode = "auto"` | `pip show pytest-asyncio` |

**The lesson code uses only the standard library** (`asyncio`, `concurrent.futures`,
`threading`). The "network" is simulated, so no internet connection is needed.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_06_asyncio_concurrency.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`async_basics.py`](src/async_basics.py) | fetching stock prices | `async def`, `await`, `asyncio.run`, `gather`, `create_task`, the blocking-call mistake |
| 2 | [`tasks_and_taskgroups.py`](src/tasks_and_taskgroups.py) | jobs that succeed, fail, or hang | `TaskGroup`, `ExceptionGroup`/`except*`, `gather(return_exceptions=True)`, `asyncio.timeout`, cancellation, `as_completed` |
| 3 | [`limits_and_queues.py`](src/limits_and_queues.py) | a rate-limited fetch, a worker pool | `Semaphore`, `Queue(maxsize)`, `task_done`/`join`, backpressure, `asyncio.Lock` |
| 4 | [`async_patterns.py`](src/async_patterns.py) | DB transactions, paginated API, signup events | `async with`, `asynccontextmanager`, async generators, `async for`, async `@retry`, an async event bus |
| 5 | [`threads_and_processes.py`](src/threads_and_processes.py) | blocking downloads, prime counting | the GIL, `ThreadPoolExecutor`, `asyncio.to_thread`, `ProcessPoolExecutor`, `threading.Lock` |
| 6 | [`concurrency_in_practice.py`](src/concurrency_in_practice.py) | fetching 20 pages from a flaky API | all of the above + transient vs permanent errors + an injected, scripted `FakeTransport` |

## How to study each lesson

1. **Read** the header, then **predict** the timings before you run the demo.
2. **Run** the demo; most print timings so you can see the difference concurrency makes:
   ```bash
   python src/lpe/modules/06_asyncio_concurrency/src/async_basics.py
   ```
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_06_asyncio_concurrency.py -k limits_and_queues -v
   ```
4. **Break it on purpose**: the "Try it yourself" tasks ask you to remove an `await`, a
   `raise`, or a lock, and watch what goes wrong. Concurrency bugs are easiest to learn by
   causing them.
5. **Debug mode**: `PYTHONASYNCIODEBUG=1 python ...` warns about blocking calls and
   coroutines that were never awaited.
6. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a concurrent link checker

Create `src/link_checker_kata.py` and tests in `tests/modules/`:

1. Define a `Transport` Protocol and a scripted `FakeTransport` (copy lesson 6's idea).
2. `check_links(urls, max_in_flight=10, timeout=2.0)` returns, for each URL, `ok`,
   `broken` (404), or `unreachable` (timeouts and transient errors after 3 attempts).
3. Pages contain links; follow them **up to depth 2** using an `asyncio.Queue`, never
   visiting the same URL twice (careful: two workers may find the same link at once).
4. Add an overall deadline: when it expires, stop cleanly and report what was skipped.
5. Test with counting (peak in flight, attempts per URL), not wall-clock timings.
6. Bonus: write an `HttpxTransport` with `httpx.AsyncClient` and check a real site.

## Notes and common pitfalls

- **Never call blocking code in a coroutine.** `time.sleep`, `requests.get`, and heavy CPU
  work freeze *every* task. Use `await asyncio.sleep`, an async library, or `asyncio.to_thread`.
- **A coroutine does nothing until awaited.** `fetch()` without `await` returns a
  coroutine object; Python warns "coroutine was never awaited" when it's garbage-collected.
- **Keep a reference to tasks** you create with `create_task`; prefer `TaskGroup`, which
  does that for you and guarantees nothing outlives the block.
- **Always re-raise `CancelledError`.** Catch it only to clean up (or use `finally`).
  Swallowing it breaks timeouts, `TaskGroup`, and shutdown.
- **`return` is not allowed in an `except*` block.** Collect results there and return after.
- **Unbounded `gather` is a denial-of-service attack on your dependencies.** Use a
  `Semaphore` or a fixed worker pool.
- **Timeouts per attempt, not just per batch**, or one hung request eats the whole budget.
- **Retry only transient errors**, with exponential back-off (and jitter, in production).
- **Async code still has race conditions** when shared state is changed across an `await`.
- **Process pools need picklable, top-level functions** and an `if __name__ == "__main__":` guard.
- **Test with counters, not stopwatches.** Timing assertions are flaky on busy CI machines.
- **Call `asyncio.run` once, at the edge** of the program. Inside async code (and inside
  async tests), just `await`.

## Further reading

- [asyncio documentation](https://docs.python.org/3/library/asyncio.html), especially
  "Coroutines and Tasks" and "Developing with asyncio"
- [Real Python: Async IO in Python](https://realpython.com/async-io-python/)
- [concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html)
- [Nathaniel J. Smith: Notes on structured concurrency](https://vorpus.org/blog/notes-on-structured-concurrency-or-go-statement-considered-harmful/)
- [Armin Ronacher: I'm not feeling the async pressure](https://lucumr.pocoo.org/2020/1/1/async-pressure/) (backpressure)
- [pytest-asyncio](https://pytest-asyncio.readthedocs.io/)
- Caleb Hattingh: *Using Asyncio in Python* (O'Reilly, 2020)
- Next: [`07_api_clients_resilience`](../07_api_clients_resilience/README.md)
