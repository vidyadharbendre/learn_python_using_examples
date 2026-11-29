# 05_design_patterns — Classic Patterns, the Pythonic Way

The sixth module in the learning path. A **design pattern** is a named, reusable solution
to a problem that keeps coming up: "I need to swap algorithms", "I need to react to
events without coupling", "this vendor's API doesn't match mine". Knowing the names gives
you and your team a shared vocabulary ("put an adapter in front of it") and a toolbox of
designs that are known to work.

Most patterns come from the 1994 "Gang of Four" (GoF) book, written for C++ and
Smalltalk. **Python makes many of them simpler**: functions are objects, classes are
callables, modules are singletons, and Protocols give you interfaces without inheritance.
Every lesson shows the classic idea *and* the idiomatic Python form, so you learn
when a plain function beats a class hierarchy.

## Goals

By the end of this module you should be able to:

- Name the problem each pattern solves, and recognize it in real code (including the stdlib).
- Implement Factory, Builder, Strategy, Command, Observer, Adapter, Facade, Decorator,
  Proxy, Chain of Responsibility, and a table-driven State machine in typed Python.
- Choose the lightest form that works: a function, a dict, a dataclass, or a class.
- Combine a few patterns in one small system without over-engineering it.
- Test each pattern through its behaviour, using the fakes and injection from 02 and 03.

## Patterns at a glance

| Pattern | Problem it solves | Pythonic form | Lesson |
|---|---|---|---|
| **Factory** | Caller shouldn't know which class to create | function + registry dict, class decorator | 1 |
| **Factory method** | Several common ways to build the same object | `@classmethod` alternative constructors | 1 |
| **Builder** | Many settings, rules that span them | fluent methods returning `Self`, validate in `build()` | 1 |
| **Singleton** | Exactly one shared instance | module-level object or `@functools.cache` getter | 1 |
| **Strategy** | Swap an algorithm at runtime | a `Callable` (function, lambda, or `__call__` object) | 2 |
| **Command** | Actions that can be undone, queued, or replayed | objects with `execute`/`undo` + stacks | 2 |
| **Observer** | Many reactions to one event, without coupling | event dataclasses + an `EventBus` | 3 |
| **Adapter** | A class has the wrong interface | wrapper class that translates | 4 |
| **Facade** | A task needs many subsystems in the right order | one class with one simple method | 4 |
| **Decorator** | Add behaviour without changing the class | `@decorator` functions; wrapper objects | 5 |
| **Proxy** | Control access to an object | wrapper that checks, delays, or refuses | 5 |
| **Chain of Responsibility** | Several handlers; the first that can, decides | a list of objects returning `Decision \| None` | 6 |
| **State** | Rules about which status changes are allowed | `StrEnum` + a dict of allowed transitions | 6 |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–04** | Closures and decorators (00), classes and Protocols (01), SOLID (02), fakes and injection (03) | earlier module READMEs |
| **Python 3.11+** | `typing.Self` and `enum.StrEnum` are new in 3.11 | `python3 --version` |
| **Virtual environment + dev tools** | Tests, lint, and type checks; mypy checks every Protocol and `ParamSpec` here | see one-time setup below |

**The lesson code uses only the standard library**: nothing extra to install to run it.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_05_design_patterns.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Patterns |
|---|---|---|---|
| 1 | [`creational_patterns.py`](src/creational_patterns.py) | file parsers, HTTP requests, app config | Factory + registry, factory method, Builder, Singleton and its alternatives |
| 2 | [`strategy_and_command.py`](src/strategy_and_command.py) | shipping costs, a text editor with undo/redo | Strategy, Command |
| 3 | [`observer_and_events.py`](src/observer_and_events.py) | order events: email, inventory, dashboard | Observer / publish-subscribe |
| 4 | [`adapter_and_facade.py`](src/adapter_and_facade.py) | a vendor payment SDK, a checkout | Adapter, Facade (with rollback) |
| 5 | [`decorators_and_proxies.py`](src/decorators_and_proxies.py) | `@retry`, `@logged`, a cached repository | function decorators, Decorator, Proxy (access control, lazy) |
| 6 | [`patterns_in_practice.py`](src/patterns_in_practice.py) | an expense approval workflow | Chain of Responsibility, State machine, Observer, Factory together |

## How to study each lesson

1. **Read** the header, then the BEFORE code (where there is one). Name the problem
   before you read the solution.
2. **Run** the demo:
   ```bash
   python src/lpe/modules/05_design_patterns/src/observer_and_events.py
   ```
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_05_design_patterns.py -k observer -v
   ```
4. **Extend** it: do the "Try it yourself" tasks. Most ask you to *add* a variant and
   count which existing lines you had to edit. With a good pattern, the answer is "none".
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a notification service

Create `src/notification_kata.py` and tests in `tests/modules/`:

1. **Strategy**: `Channel` callables for email, SMS, and push, each returning a delivery id.
2. **Factory**: `channel_for("sms")` from a registry; unknown names raise a clear error.
3. **Decorator**: wrap any channel with `@retry` and a `RateLimitedChannel` (max N per minute,
   with the clock injected so tests don't wait).
4. **Adapter**: adapt a fictional `LegacySmsGateway.send_text(number, body) -> int` (status
   code) to your `Channel` type, mapping failure codes to exceptions.
5. **Observer**: publish `NotificationSent` / `NotificationFailed`; an audit subscriber records them.
6. **Command**: queue `SendNotification` commands and replay the failed ones.
7. Test every pattern through behaviour, and make ruff and mypy pass.

## Notes and common pitfalls

- **Patterns are a vocabulary, not a goal.** Don't start with "which pattern should I
  use?"; start with the problem. If an `if` with two branches is clear, keep it.
- **In Python, try the function first.** A strategy is usually a function; a factory is
  often a dict of classes; a singleton is usually a module-level object.
- **Classic singletons are global state in disguise.** They make tests leak into each
  other. Create one object at startup and pass it in (02_solid, DIP).
- **`functools.wraps` in every decorator**, or tracebacks, docs, and `pytest` output show
  `wrapper` instead of the real function name.
- **Only retry what can recover.** Retry `ConnectionError` and timeouts; never retry a
  `KeyError` or a bug. Inject `sleep` so tests run instantly.
- **Caches need invalidation.** A caching wrapper that ignores writes returns stale data.
- **Observers run in the publisher's thread.** A slow or failing subscriber affects the
  publisher unless you isolate errors (lesson 3) or use a queue (module 06).
- **Facades must undo partial work** (compensation) when a later step fails.
- **Patterns overlap.** Decorator and Proxy look identical in code; the difference is the
  intent. Strategy and Command are both "behaviour as a value". Names are for communication.

## Further reading

- [Refactoring.Guru: Design Patterns](https://refactoring.guru/design-patterns), illustrated, every pattern
- [Brandon Rhodes: Python Design Patterns](https://python-patterns.guide/), the Pythonic view
- [Peter Norvig: Design Patterns in Dynamic Languages](https://norvig.com/design-patterns/)
- Gamma, Helm, Johnson, Vlissides: *Design Patterns* (1994), the original "Gang of Four" book
- Harry Percival and Bob Gregory: [*Architecture Patterns with Python*](https://www.cosmicpython.com/) (free online)
- [Jack Diederich: "Stop Writing Classes"](https://www.youtube.com/watch?v=o9pEzgHorH0) (PyCon 2012)
- Next: [`06_asyncio_concurrency`](../06_asyncio_concurrency/README.md)
