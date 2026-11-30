# 10_storage_caching — Storing Data Correctly, and Reading It Fast

The eleventh module in the learning path. Every service eventually needs to **store**
data it can trust and **read** it quickly under load. This module covers both halves:
a database that enforces its own rules, code that keeps storage behind clean
interfaces, schemas that change safely, and caches that speed up reads without serving
stale data.

```
                         reads                                      writes
 request ─► cache ── hit ──────────► response      request ─► unit of work ─► database ─► COMMIT
              │ miss                                          (repositories,   (constraints,    │
              ▼                                                one transaction) migrations)     ▼
            database ─► fill cache (TTL) ─► response                               invalidate cache keys
```

## Goals

By the end of this module you should be able to:

- Use SQLite with explicit transactions, parameterized queries, constraints, and indexes.
- Store money as integer cents and timestamps as ISO-8601 UTC.
- Hide storage behind **Repository** and **Unit of Work** interfaces, and prove a fake
  matches the real implementation with **contract tests**.
- Prevent lost updates with **optimistic locking** (a version column).
- Evolve a schema with ordered, transactional **migrations**.
- Cache with `lru_cache`, TTL, and LRU caches, and choose cache keys that can't leak data.
- Run **cache-aside** in front of a database, with invalidation, negative caching, TTL
  jitter, stampede protection, and versioned keys.

## Which tool for which problem?

| Problem | Tool | Lesson |
|---|---|---|
| Half-finished writes after an error | a transaction (`BEGIN`/`COMMIT`/`ROLLBACK`) or unit of work | 1, 2 |
| Bad data slipping past a code bug | `NOT NULL`, `UNIQUE`, `CHECK`, `FOREIGN KEY` | 1 |
| Rounding errors in money | integer cents in the database, `Decimal` in Python | 1, 6 |
| Slow lookups on a big table | an index (check with `EXPLAIN QUERY PLAN`) | 1 |
| Tests need a real database | repository Protocol + in-memory fake + contract tests | 2 |
| Two users overwrite each other's changes | a `version` column (optimistic locking) | 2, 6 |
| The schema has to change in production | numbered migrations + `PRAGMA user_version` | 3, 6 |
| An expensive pure function | `functools.lru_cache` / `functools.cache` | 4 |
| Data that changes occasionally | a TTL cache; cache-aside with invalidation on write | 4, 5, 6 |
| Many keys expiring at once | TTL jitter | 5 |
| A popular key expires and floods the database | per-key locking (stampede protection) | 5 |
| Invalidating a whole group of keys | a version number in the key | 5, 6 |

## Prerequisites and installation

| What | Why | How to check / install |
|---|---|---|
| **Modules 00–09** | Context managers (00), Protocols and DIP (01–02), fakes (03), decorators (05), threads (06), first SQLite use (09) | earlier module READMEs |
| **Python 3.11+** | `typing.Self`, `datetime.UTC` | `python3 --version` |
| **Basic SQL** | `CREATE TABLE`, `INSERT`, `SELECT`, `JOIN`, `UPDATE` | [SQLite tutorial](https://www.sqlitetutorial.net/) |

**Nothing to install**: `sqlite3`, `functools`, and `threading` are standard library.
The Redis-like cache is an in-memory fake (`FakeRedis`) with the same method shapes, so
lessons run offline and in CI. Lesson 5 explains how to swap in a real Redis server.

One-time setup from the repository root (skip if already done):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests/modules/test_10_storage_caching.py   # should end with "passed"
```

## Lessons

Work through them in order. Each file starts with a header covering what you will learn,
prerequisites, how to run and test it, exercises, and further reading.

| # | Lesson | Example | Key tools |
|---|---|---|---|
| 1 | [`sqlite_essentials.py`](src/sqlite_essentials.py) | customers, products, orders | explicit transactions, constraints, `PRAGMA foreign_keys`, SQL injection, integer cents, `EXPLAIN QUERY PLAN` |
| 2 | [`repository_and_unit_of_work.py`](src/repository_and_unit_of_work.py) | bank accounts and transfers | Repository and UoW Protocols, SQLite and in-memory implementations, explicit commit, optimistic locking |
| 3 | [`schema_migrations.py`](src/schema_migrations.py) | a customers table growing over 4 versions | `PRAGMA user_version`, transactional migrations, backfills, downgrade protection |
| 4 | [`caching_basics.py`](src/caching_basics.py) | shipping zones, exchange rates | `lru_cache`, `cache_info()`, mutable-result pitfall, TTL cache, LRU with `OrderedDict`, cache keys |
| 5 | [`cache_aside_and_invalidation.py`](src/cache_aside_and_invalidation.py) | a product catalogue behind a Redis-like cache | cache-aside, JSON serialization, invalidation, negative caching, jitter, stampede protection, versioned keys |
| 6 | [`storage_in_practice.py`](src/storage_in_practice.py) | a cached product catalogue service | migrations at startup, cents, optimistic locking, invalidate-after-commit, list caching, query counting |

## How to study each lesson

1. **Read** the header, then run the demo and connect each line of output to the code:
   ```bash
   python src/lpe/modules/10_storage_caching/src/cache_aside_and_invalidation.py
   ```
2. **Test** it (each header lists its `-k` filter):
   ```bash
   python -m pytest tests/modules/test_10_storage_caching.py -k repository_and_unit_of_work -v
   ```
   Notice that every lesson 2 test runs **twice**, as `[sqlite]` and `[memory]`.
3. **Inspect a real database file**: lesson 6 creates one; open it with the `sqlite3`
   shell (`.schema`, `PRAGMA user_version;`, `SELECT * FROM products;`).
4. **Break it on purpose**: remove a constraint, an invalidation, or a lock, and see
   which test fails. That's the fastest way to understand why each one exists.
5. **Check quality** before moving on: `pre-commit run --all-files`

## Exercises (module level): a library-loans store

Create `src/loans_store_kata.py` and tests in `tests/modules/`:

1. **Schema** (as migrations): `members`, `books` (with `copies_total`), and `loans`
   (`member_id`, `book_id`, `borrowed_at`, `returned_at`), with constraints and indexes.
2. **Repositories + UoW**: SQLite and in-memory versions, with contract tests for both.
3. **Rule**: `borrow(member, book)` fails if all copies are out or the member already has
   5 loans. Two members borrowing the last copy at the same time must not both succeed.
4. **Migration 2**: add `due_at` and backfill it as `borrowed_at + 21 days`.
5. **Cache**: cache-aside for `book_availability(book_id)` with a 60 s TTL, invalidated
   by `borrow` and `return_book` after the commit.
6. Test the constraints, the race (optimistic locking or a conditional `UPDATE`), the
   migration on existing data, and that the cache never shows a stale availability.

## Notes and common pitfalls

- **`PRAGMA foreign_keys = ON` on every connection.** SQLite ignores foreign keys without it.
- **Know where your transactions are.** Python's default `sqlite3` mode starts them
  implicitly before `INSERT`/`UPDATE`; `isolation_level=None` plus explicit `BEGIN` is clearer.
- **Never build SQL with f-strings from input.** Use `?` or `:name` parameters.
  (Identifiers such as table names can't be parameters: never take them from input.)
- **Money is integer cents** (or `Decimal` stored as text). `REAL` can't hold 0.10 exactly.
- **Indexes speed up reads and slow down writes.** Add them for real query patterns,
  and check with `EXPLAIN QUERY PLAN`.
- **A fake is only useful if it behaves like the real thing.** Contract tests keep them honest.
- **Never edit a migration that has run somewhere.** Add a new one.
- **Cache only what's safe to be slightly old**, and decide *how* old (the TTL).
- **Everything that changes the answer belongs in the cache key**: user tier, language,
  currency, and a version. A missing part leaks one user's data to another.
- **Don't cache mutable objects in-process**; callers can change the shared copy.
- **Invalidate after the commit, and delete rather than overwrite.**
- **Cache "not found" too, briefly**, or repeated lookups of missing keys hit the database every time.
- **Measure**: count hits, misses, and real queries. A cache that never hits is just overhead.

## Further reading

- [Python `sqlite3` documentation](https://docs.python.org/3/library/sqlite3.html)
- [SQLite: foreign keys](https://www.sqlite.org/foreignkeys.html), [query planner](https://www.sqlite.org/queryplanner.html)
- [Use the Index, Luke](https://use-the-index-luke.com/): indexing, explained for developers
- Percival & Gregory: [*Architecture Patterns with Python*](https://www.cosmicpython.com/) (repository, unit of work)
- [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html): migrations in production
- [AWS ElastiCache: caching strategies](https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/Strategies.html)
- [Scaling Memcache at Facebook](https://www.usenix.org/system/files/conference/nsdi13/nsdi13-final170_update.pdf) (NSDI 2013)
- Martin Kleppmann: *Designing Data-Intensive Applications* (2017), chapters 3 and 7
- Next: [`11_observability`](../11_observability/README.md)
