# Capstones — Build Something Real

The modules (`src/lpe/modules/00_basics` to `12_clean_architecture`) teach one idea at a
time, with worked examples. **Capstones are where you build**: each one is a small but
complete product that combines several modules, specified the way a real ticket or design
doc would be.

## How every capstone works

| Part | Where | Use it to... |
|---|---|---|
| **Spec** | `NN_name/README.md` | understand what to build: requirements, milestones, public API, stretch goals |
| **Acceptance tests** | `tests/capstones/test_NN_name.py` | check your work, milestone by milestone (`-k m1`, `-k m2`, ...) |
| **Reference solution** | `NN_name/<package>/` | compare approaches *after* you've built yours |

The workflow:

1. Read the spec. Create your own folder (outside this repo, or a git-ignored one), with a
   package of the same name, for example `~/capstones/01/taskrunner/`.
2. Run the acceptance tests against **your** code:
   ```bash
   LPE_CAPSTONE_01_DIR=~/capstones/01 python -m pytest tests/capstones/test_01_cli_taskrunner.py -k m1 -v
   ```
   Each capstone has its own variable (`LPE_CAPSTONE_01_DIR`, `LPE_CAPSTONE_02_DIR`, ...),
   pointing at the folder that *contains* your package. Without it, the tests run
   against the reference solution, which is how CI keeps them honest.
3. Make milestone 1 pass, then 2, and so on. Commit as you go.
4. Read the reference solution and the spec's "design notes". Where did you choose
   differently, and why?
5. Try a stretch goal.

## Shared building blocks: `lpe.common`

Capstones share a small typed library, [`src/lpe/common/`](../common/__init__.py), so they
don't each reinvent the same plumbing. Your implementations may use it too:

| Module | Gives you |
|---|---|
| `lpe.common.errors` | `AppError` and subclasses with `code`, `http_status`, and `retryable` |
| `lpe.common.retry` | `RetryPolicy` (back-off + jitter), `retry_call`, `aretry_call`, `@retrying` |
| `lpe.common.time` | `Clock` protocol, `SystemClock`, `FixedClock` for tests |
| `lpe.common.config` | `AppSettings` (pydantic-settings, `LPE_` prefix) and `load_settings` |
| `lpe.common.logging` | `configure_logging` (structlog, JSON or console) and `get_logger` |
| `lpe.common.di` | a tiny `Container` for composition roots, with `override` for tests |

## The capstones

| # | Capstone | You build | Combines modules | Status |
|---|---|---|---|---|
| 01 | [`cli_taskrunner`](01_cli_taskrunner/README.md) | a "make"-like task runner: TOML tasks, dependency graph, retries, up-to-date checks, CLI | 03, 04, 05, 07, 09, 12 | ready |
| 02 | [`async_api_client`](02_async_api_client/README.md) | a typed async SDK for a paginated, rate-limited API, with retries and a circuit breaker | 04, 06, 07 | ready |
| 03 | `fastapi_service` | a REST service with auth, validation, persistence, and Problem Details errors | 04, 08, 10 | planned |
| 04 | `async_worker` | a background job queue: SQLite-backed, concurrent workers, retries, dead letters, graceful shutdown | 06, 07, 10 | planned |
| 05 | `plugin_arch` | a plugin system: discovery, a versioned plugin API, isolation of failing plugins | 01, 02, 05, 12 | planned |
| 06 | `ingestion_pipeline` | an end-to-end ETL job from files and an API into a warehouse, with reconciliation | 07, 09, 10 | planned |
| 07 | `pubsub_sim` | an in-process message broker: topics, consumer groups, acks, redelivery | 05, 06 | planned |
| 08 | `cache_storage` | a key-value store with TTL, LRU eviction, and an append-only log with compaction | 10 | planned |
| 09 | `observability_stack` | logs, metrics, traces, and SLO alerts for a running service | 08, 11 | planned |
| 10 | `clean_arch_app` | a complete application in clean-architecture layers with CLI and HTTP adapters | everything | planned |

Each capstone is independent; do them in any order, though they grow in scope roughly by
number.
