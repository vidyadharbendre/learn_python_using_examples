# 01_oop_foundations — Object-Oriented Programming

The second module in the learning path. Eight runnable lessons take you from your first
class to the tools production code uses every day: properties, abstract base classes,
Protocols, composition, special methods, dataclasses, and enums.

## Goals

By the end of this module you should be able to:

- Model real things as classes with clear state (attributes) and behaviour (methods).
- Protect an object's data with validation, using `@property` and the `_internal` convention.
- Choose between instance methods, `@classmethod` (alternative constructors), and `@staticmethod`.
- Use inheritance for true "is-a" relationships, with `super()` and abstract base classes.
- Write polymorphic code with duck typing, checked by mypy through `typing.Protocol`.
- Prefer composition ("has-a") and inject dependencies so code is easy to test.
- Make objects work with `==`, `<`, `+`, `len()`, `in`, and `for` via special methods.
- Replace boilerplate with `@dataclass` and magic strings with `Enum`.

## The four pillars of OOP, and where to find them

| Pillar | Meaning | Lesson |
|---|---|---|
| **Encapsulation** | An object guards its own data | 2 `encapsulation.py` |
| **Abstraction** | Expose *what* an object does, hide *how* | 4 `inheritance.py` (ABCs), 5 `polymorphism.py` (Protocols) |
| **Inheritance** | A child class reuses and extends a parent class | 4 `inheritance.py` |
| **Polymorphism** | One interface, many implementations | 5 `polymorphism.py` |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Module 00_basics** | Functions, exceptions, and type hints are used throughout | `src/lpe/modules/00_basics/README.md` |
| **Python 3.11+** | `typing.Self` and `enum.StrEnum` are new in 3.11 | `python3 --version` |
| **Virtual environment + dev tools** | Tests, lint, type checks | see one-time setup below |

**The lesson code uses only the standard library** (`abc`, `dataclasses`, `enum`,
`functools`, `decimal`, `typing`): nothing extra to install to *run* it.

One-time setup from the repository root (skip if you did it for 00_basics):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_01_oop_foundations.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
how to run and test it, exercises, and links to the official docs.

| # | Lesson | Topics | Example |
|---|---|---|---|
| 1 | [`classes_and_objects.py`](src/classes_and_objects.py) | `class`, `__init__`, `self`, instance vs class attributes, `__repr__`/`__str__` | `BankAccount` |
| 2 | [`encapsulation.py`](src/encapsulation.py) | `_internal`, `@property`, setters, read-only and computed attributes, name mangling | `Temperature`, `User` |
| 3 | [`class_and_static_methods.py`](src/class_and_static_methods.py) | `@classmethod` alternative constructors, `@staticmethod`, `typing.Self`, class-level state | `SimpleDate`, `Pizza` |
| 4 | [`inheritance.py`](src/inheritance.py) | parent/child classes, overriding, `super()`, `ABC` + `@abstractmethod`, MRO | `Animal` → `Dog`, `Cat`, `Puppy` |
| 5 | [`polymorphism.py`](src/polymorphism.py) | shared interfaces, duck typing, `typing.Protocol` | `Shape`, `Notifier` |
| 6 | [`composition.py`](src/composition.py) | has-a vs is-a, delegation, dependency injection, test fakes | `Car` + `Engine` |
| 7 | [`special_methods.py`](src/special_methods.py) | `__eq__`/`__hash__`, `@total_ordering`, `__add__`, `NotImplemented`, container protocol | `Money`, `Playlist` |
| 8 | [`dataclasses_and_enums.py`](src/dataclasses_and_enums.py) | `@dataclass`, `field(default_factory=...)`, `__post_init__`, `frozen`, `Enum`/`StrEnum` | `Point`, `Order` |

## How to study each lesson

1. **Read** the header docstring and the code.
2. **Predict** what the demo will print, then **run** it:
   ```bash
   python src/lpe/modules/01_oop_foundations/src/inheritance.py
   ```
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_01_oop_foundations.py -k inheritance
   ```
4. **Exercise**: do the "Try it yourself" tasks in the header and add a test for each.
5. **Explore** interactively: `python -i <lesson file>`, then try `help(Dog)`,
   `vars(my_object)`, `Dog.__mro__`, `dir(Money)`.
6. **Check quality** before moving on:
   ```bash
   pre-commit run --all-files
   ```

## Exercises (module level): a small library system

Combine the lessons in a new file `src/library.py`:

1. `Book` as a **frozen dataclass** (`isbn`, `title`, `author`), and a `Genre` **enum**.
2. `Member` with a validated `email` **property**, and `Member.from_csv_row(row)` as a
   **classmethod**.
3. An abstract `LoanPolicy` with `max_books()` and `loan_days()`; `StudentPolicy` and
   `StaffPolicy` **inherit** from it.
4. `Library` **composes** a catalogue (`dict[str, Book]`) and an injected `LoanPolicy`;
   it supports `len(library)` and `isbn in library` via **special methods**.
5. `checkout(member, isbn)` raises custom exceptions (`BookUnavailableError`,
   `LoanLimitError`).
6. Write tests with a fake policy (composition makes this easy). Make ruff and mypy pass.

## Notes and common pitfalls

- **Forgetting `self`**: every instance method's first parameter is `self`.
- **Mutable class attributes**: `items = []` at class level is shared by *all* instances.
  Create lists in `__init__`, or use `field(default_factory=list)` in a dataclass.
- **`__eq__` without `__hash__`**: defining `__eq__` sets `__hash__` to `None`, so the
  objects can't go in sets or be dict keys. Define both, from the same fields.
- **Deep inheritance trees**: more than about two levels is a smell. Reach for composition.
- **Overusing getters/setters**: start with plain attributes; switch to `@property` later
  when you need validation. Callers' code doesn't change.
- **Shadowing stdlib modules**: files are named `dataclasses_and_enums.py`, not
  `dataclasses.py`, for this reason.
- **Why load-by-path in tests?** The folder name `01_oop_foundations` starts with a digit,
  so it is not importable as a package; the tests load each lesson from its file path.

## Further reading

- [Python Tutorial, chapter 9: Classes](https://docs.python.org/3/tutorial/classes.html): read alongside lessons 1–4
- [Data model reference](https://docs.python.org/3/reference/datamodel.html): every special method
- [dataclasses](https://docs.python.org/3/library/dataclasses.html) · [enum HOWTO](https://docs.python.org/3/howto/enum.html) · [abc](https://docs.python.org/3/library/abc.html)
- [PEP 544: Protocols](https://peps.python.org/pep-0544/)
- [Real Python: OOP in Python](https://realpython.com/python3-object-oriented-programming/)
- *Fluent Python* (2nd ed.), Luciano Ramalho: chapters on the data model and classes
- Next: [`02_solid`](../02_solid/README.md) builds on composition and Protocols
