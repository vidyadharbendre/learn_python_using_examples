# 08_fastapi_service — Building a Web API with FastAPI

The ninth module in the learning path. Module 07 *called* APIs; now you **build** one.
FastAPI turns type-hinted functions into HTTP endpoints, validating every request with
pydantic (module 04) and generating interactive documentation automatically. By the end
you'll have built a small orders service with authentication, ownership checks,
idempotent POSTs, pagination, and one consistent error format.

```
request ─► middleware ─► routing ─► dependencies ─────────► endpoint ─► response_model ─► response
          (request ID,   (/v1/...)  (auth, settings,         (your       (filters fields,
           timing, CORS)             repository, pagination)  function)   serializes)
                              └──── errors anywhere ─► exception handlers ─► Problem Details JSON
```

## Goals

By the end of this module you should be able to:

- Write endpoints with path, query, header, and body parameters, validated by type hints.
- Separate input and output models so secrets never leak, and return correct status codes.
- Return one consistent error format (RFC 9457 Problem Details) for every kind of failure.
- Use `Depends` for settings, repositories, authentication, pagination, and units of work,
  and replace any of them in tests with `dependency_overrides`.
- Structure a service with routers, an app factory, lifespan resources, and middleware.
- Choose between `async def` and `def` endpoints, call upstream APIs safely, and run
  background tasks.
- Test everything in-process with `TestClient`: no server, no network.

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–07** | pydantic (04), DIP and fakes (02–03), state machines (05), asyncio (06), httpx and idempotency (07) | earlier module READMEs |
| **Python 3.11+** | `StrEnum`, `asyncio.TaskGroup`, `typing.Self` | `python3 --version` |
| **The `fastapi` extra** | FastAPI, uvicorn (the server), and httpx2 (used by `TestClient`) are **optional** dependencies of this project | `pip install -e ".[dev,fastapi]"` |
| **Basic HTTP** | Methods, status codes, headers, JSON | [MDN: HTTP overview](https://developer.mozilla.org/docs/Web/HTTP/Overview) |

```bash
python3 -m venv .venv            # skip if you already have it
source .venv/bin/activate
pip install -e ".[dev,fastapi]"  # note the extra: [dev,fastapi]
python -c "import fastapi; print(fastapi.__version__)"
python -m pytest tests/modules/test_08_fastapi_service.py   # should end with "passed"
```

Without the extra, the module's tests are **skipped** (with a hint), not failed.

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`first_endpoints.py`](src/first_endpoints.py) | a notes API (CRUD) | `@app.get/post/put/delete`, `Path`, `Query`, body models, status codes, `HTTPException`, `TestClient`, `/docs` |
| 2 | [`validation_and_errors.py`](src/validation_and_errors.py) | user registration | input vs output models, `response_model`, `SecretStr`, exception handlers, Problem Details, no leaked inputs or stack traces |
| 3 | [`dependency_injection.py`](src/dependency_injection.py) | a books API with API keys | `Depends`, `Annotated` aliases, sub-dependencies, `Header`, `yield` dependencies (unit of work), `dependency_overrides` |
| 4 | [`routers_and_structure.py`](src/routers_and_structure.py) | an inventory service | `APIRouter`, `create_app()` factory, `lifespan`, `app.state`, middleware, `ContextVar` request IDs, CORS, health checks |
| 5 | [`async_endpoints_and_background.py`](src/async_endpoints_and_background.py) | a weather gateway | `async def` vs `def`, a shared `httpx.AsyncClient`, 502/504 mapping, fan-out with `gather`, `BackgroundTasks` |
| 6 | [`service_in_practice.py`](src/service_in_practice.py) | an orders service | layers (HTTP → service → repository), ownership checks, idempotency keys, state transitions, `Page[T]` |

## How to study each lesson

1. **Read** the header, then **run the demo**. It prints each request and response:
   ```bash
   python src/lpe/modules/08_fastapi_service/src/first_endpoints.py
   ```
2. **Serve it** and explore the interactive docs at <http://127.0.0.1:8000/docs>:
   ```bash
   python src/lpe/modules/08_fastapi_service/src/first_endpoints.py --serve
   ```
   (Lesson files start with a digit-prefixed folder, so they can't be imported as
   `uvicorn module:app`; `--serve` calls `uvicorn.run(app)` for you.)
3. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_08_fastapi_service.py -k validation_and_errors -v
   ```
4. **Exercise**: do the "Try it yourself" tasks, writing a test for each change.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a bookmarks service

Create `src/bookmarks_kata.py` (with a `create_app(settings, repository)` factory) and tests:

1. `POST /v1/bookmarks` (URL, title, tags), `GET /v1/bookmarks?tag=&limit=&offset=`,
   `GET/DELETE /v1/bookmarks/{id}`, using input and output models.
2. Authenticate with an API key; users see and delete only **their own** bookmarks (404 otherwise).
3. Reject duplicate URLs per user with a 409 Problem Details response.
4. Add `GET /v1/bookmarks/{id}/preview` that fetches the page title from the URL with a
   shared `httpx.AsyncClient`; map timeouts to 504 and failures to 502. Test it with
   `httpx.MockTransport`.
5. Add request-ID middleware, liveness/readiness endpoints, and a lifespan that opens and
   closes the HTTP client.
6. Test every endpoint, including the error cases, with `TestClient` and `dependency_overrides`.

## Notes and common pitfalls

- **Order matters for routes.** `/notes/search` must be declared before `/notes/{note_id}`,
  or "search" is parsed as an ID (and fails with 422).
- **Never return your storage model directly.** Use a separate output model (or
  `response_model`) so password hashes and internal fields can't leak.
- **The default 422 response echoes the submitted input**, passwords included. Override
  the `RequestValidationError` handler (lesson 2) for anything handling secrets.
- **Don't block in `async def`.** No `time.sleep`, `requests`, or heavy CPU work there;
  use `def` endpoints (thread pool), async libraries, or `asyncio.to_thread`.
- **Create shared clients once**, in the lifespan, and close them at shutdown. A new
  `httpx.AsyncClient` per request throws away connection pooling.
- **Prefer an app factory** over a module-level `app`: each test gets a fresh app, and
  configuration is passed in, not read from globals.
- **`with TestClient(app)`** is needed to run lifespan startup and shutdown; without
  `with`, resources from the lifespan don't exist.
- **Clear `dependency_overrides`** after each test (a fixture with `yield` makes it automatic).
- **Return 404, not 403, for other users' resources**, so IDs can't be probed.
- **`BackgroundTasks` is not a job queue.** Tasks run in the same process after the
  response: no retries, and they're lost on a restart. Use a real queue for important work.
- **Use `Decimal` for money.** pydantic serializes it as a JSON string (`"17.00"`), so
  clients don't lose precision.
- **Starlette 1.x** removed `on_startup`/`on_shutdown`; use `lifespan=`. Its `TestClient`
  uses the `httpx2` package (included in this project's `fastapi` extra).

## Further reading

- [FastAPI documentation](https://fastapi.tiangolo.com/): the tutorial, then "Advanced User Guide"
- [FastAPI: Concurrency and async/await](https://fastapi.tiangolo.com/async/)
- [Starlette documentation](https://www.starlette.io/) (FastAPI is built on it)
- [RFC 9457: Problem Details for HTTP APIs](https://www.rfc-editor.org/rfc/rfc9457)
- [OWASP API Security Top 10](https://owasp.org/API-Security/)
- [Zalando RESTful API Guidelines](https://opensource.zalando.com/restful-api-guidelines/)
- [Uvicorn: deployment](https://www.uvicorn.org/deployment/)
- Next: [`09_data_ingestion_pipeline`](../09_data_ingestion_pipeline/README.md)
