# 04_pydantic_models — Validated Data with Pydantic v2

The fifth module in the learning path. Python's type hints are not checked at runtime, so
data arriving from outside your program (JSON from an API, a web form, environment
variables) can be anything. **Pydantic** turns type hints into runtime validation: you
describe the shape of your data once, and pydantic checks it, converts what it safely
can, and raises one clear error listing everything that's wrong.

The guiding idea for the whole module is to **validate at the edges, trust inside**:
untrusted data becomes a typed model at the boundary, and the rest of the code works
with objects it can rely on.

```
 raw input ──► [ pydantic model ] ──► typed objects ──► business logic ──► model_dump() ──► JSON out
 (dict/JSON/env)   validate + convert       (trusted)                       serialize
```

## Goals

By the end of this module you should be able to:

- Define models with required, optional, and defaulted fields, and read `ValidationError`s.
- Express rules declaratively with `Field`, `Annotated` types, `Literal`, enums, and `Decimal`.
- Write field and model validators for rules that types can't express.
- Validate nested JSON, map camelCase APIs to snake_case code, and control serialization.
- Load typed, validated configuration from environment variables and `.env` files.
- Build a robust input boundary: discriminated unions, `TypeAdapter`, and partial failure.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–03** | Classes, dataclasses, enums, `match`, and testing with fixtures/`monkeypatch` | earlier module READMEs |
| **Python 3.11+** | Matches the project's target (`Self`, `StrEnum`, `assert_never`) | `python3 --version` |
| **pydantic 2.11+** | The library this module teaches | `python -c "import pydantic; print(pydantic.VERSION)"` |
| **pydantic-settings** | Lesson 5; a separate package since pydantic v2 | `python -c "import pydantic_settings"` |
| **mypy + pydantic plugin** | Already configured (`plugins = ["pydantic.mypy"]`): mypy then checks model constructors | `mypy src` |

Both pydantic packages are project dependencies, so there is nothing extra to install.
One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_04_pydantic_models.py   # should end with "passed"
```

> **Pydantic v1 vs v2.** Many tutorials online are for v1. If you see `.dict()`, `.json()`,
> `parse_obj()`, `@validator`, or `class Config:`, translate them to v2's `model_dump()`,
> `model_dump_json()`, `model_validate()`, `@field_validator`, and `model_config = ConfigDict(...)`.
> See the [migration guide](https://docs.pydantic.dev/latest/migration/).

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`model_basics.py`](src/model_basics.py) | `User`, compared with a plain dataclass | `BaseModel`, coercion, `model_validate(_json)`, `ValidationError.errors()`, `model_dump(_json)` |
| 2 | [`field_constraints.py`](src/field_constraints.py) | `Product` catalogue entry | `Field`, `Annotated` types, `Decimal` money, `Literal`, `StrEnum`, `extra="forbid"`, strict mode |
| 3 | [`custom_validators.py`](src/custom_validators.py) | `SignupForm`, `Booking` | `@field_validator` (before/after), `@model_validator`, `AfterValidator`, `@computed_field`, `SecretStr` |
| 4 | [`nested_and_serialization.py`](src/nested_and_serialization.py) | `Order` → `Customer` → `Address`, `LineItem`s | nested models, camelCase aliases, `model_dump(mode="json")`, `frozen`, `model_copy`, JSON Schema |
| 5 | [`settings_and_config.py`](src/settings_and_config.py) | `AppSettings` with a nested database config | `BaseSettings`, `env_prefix`, `.env` files, `env_nested_delimiter`, priority order, fail-fast |
| 6 | [`pydantic_in_practice.py`](src/pydantic_in_practice.py) | a batch of payment webhook events | discriminated unions, `TypeAdapter`, partial success, `match` + `assert_never` |

## Which tool for which rule?

| The rule is about... | Use | Example from the lessons |
|---|---|---|
| the **type** | a type hint | `id: int`, `signup_date: date \| None` |
| a **range, length, or pattern** | `Field(...)` / `Annotated[..., Field(...)]` | `Money`, `Sku`, `name` length |
| a **fixed set of choices** | `Literal[...]` or an `Enum` | `status`, `Size`, `Currency` |
| **cleaning raw input** first | `@field_validator(..., mode="before")` | lowercasing `username` |
| **one field**, needs code | `@field_validator` or `AfterValidator` | `CountryCode`, password length |
| **several fields together** | `@model_validator(mode="after")` | passwords match, check-out after check-in |
| a **derived value** | `@computed_field` (or a plain `@property` if it shouldn't be dumped) | `Booking.total` vs `Order.total` |
| **which shape** to use | discriminated union | webhook `type` field |

## How to study each lesson

1. **Read** the header, then the models. Before running, predict which inputs will fail.
2. **Run** the demo; every lesson prints both valid results and the errors for bad input:
   ```bash
   python src/lpe/modules/04_pydantic_models/src/field_constraints.py
   ```
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_04_pydantic_models.py -k field_constraints -v
   ```
4. **Explore** in a Python shell: call `Model.model_json_schema()` and `err.errors()`.
5. **Exercise**: do the "Try it yourself" tasks.
6. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a validated job-application API

Create `src/job_application_kata.py` and tests in `tests/modules/`:

1. **Models**: `Applicant` (name, email, years_experience ≥ 0, skills max 10) and
   `Application` (job_id matching `^JOB-\d{5}$`, applicant, `submitted_at`, salary
   expectation as `Decimal` with a currency `Literal`).
2. **Validators**: normalise skills to lowercase without duplicates (before mode); reject
   salary expectations above 1,000,000; a senior job (`job_id` ending in `9`) needs ≥ 5 years.
3. **API shape**: accept camelCase input (`yearsExperience`), dump camelCase JSON without nulls.
4. **Settings**: an `ApplicationSettings` with `LPE_MAX_APPLICATIONS_PER_DAY` (default 3).
5. **Batch**: `parse_applications(raw: list[dict])` that returns good applications plus
   readable errors (`application[2] applicant.email: ...`).
6. Test every rule, including the error `type` and `loc`, and make ruff and mypy pass.

## Notes and common pitfalls

- **Coercion is lax by default.** `"42"` becomes `42` and `"true"` becomes `True`. That's
  great for env vars and forms; use `strict=True` (or `StrictInt`) where it would hide bugs.
- **Use `Decimal` for money**, and pass it as a *string* (`"19.99"`), not a float.
- **`extra` defaults to `"ignore"`**: misspelled keys vanish silently. Use `"forbid"` for
  data you control (configs, your own APIs). Be more lenient with third-party payloads,
  which may add fields at any time.
- **`model_copy(update=...)` does not validate**, and neither does attribute assignment
  unless you set `validate_assignment=True`. Re-validate untrusted values.
- **Validators raise `ValueError`** (or `AssertionError`), not `ValidationError`; pydantic wraps them.
- **Test error `type`s and `loc`s, not messages.** `"string_too_short"` is stable; English
  wording can change between pydantic versions.
- **`.env` is git-ignored; `.env.example` is committed.** The example holds placeholder
  values only. A test checks that it lists only real settings.
- **Settings are read once, at startup.** Pass the settings object inward (02_solid, DIP)
  instead of calling `AppSettings()` from deep inside business code.
- **Why load-by-path in tests?** The folder `04_pydantic_models` starts with a digit, so it
  is not importable as a package; the tests load each lesson from its file path.

## Further reading

- [Pydantic documentation](https://docs.pydantic.dev/latest/): start with "Concepts → Models"
- [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)
- [Pydantic mypy plugin](https://docs.pydantic.dev/latest/integrations/mypy/)
- [Migration guide v1 → v2](https://docs.pydantic.dev/latest/migration/)
- [Alexis King: Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/)
- [The Twelve-Factor App: Config](https://12factor.net/config)
- Next: [`05_design_patterns`](../05_design_patterns/README.md)
