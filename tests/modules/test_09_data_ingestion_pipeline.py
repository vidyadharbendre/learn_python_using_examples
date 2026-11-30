"""Tests for module 09_data_ingestion_pipeline.

Pipelines are tested on the properties that make them trustworthy, not just on happy
paths:

- **Streaming**: readers are lazy (taking 3 records doesn't read the whole file).
- **Nothing lost**: every input record is loaded, quarantined, or counted as a duplicate.
- **Idempotency**: running twice gives the same database as running once.
- **Atomicity**: a file that fails halfway leaves no rows behind.

All file work happens in pytest's ``tmp_path`` (a fresh temporary folder per test).

Run all:        python -m pytest tests/modules/test_09_data_ingestion_pipeline.py
Run one lesson: python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k pipeline_in_practice
"""

from __future__ import annotations

import asyncio
import gzip
import importlib.util
import itertools
import json
import os
import sqlite3
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

LESSONS_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "lpe"
    / "modules"
    / "09_data_ingestion_pipeline"
    / "src"
)


def load_lesson(name: str) -> ModuleType:
    module_name = f"etl_{name}"
    spec = importlib.util.spec_from_file_location(module_name, LESSONS_DIR / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # pydantic and @dataclass need this
    spec.loader.exec_module(module)
    return module


reading = load_lesson("reading_sources")
validating = load_lesson("validate_and_quarantine")
transforming = load_lesson("transform_and_enrich")
loading = load_lesson("incremental_and_idempotent")
fetching = load_lesson("async_fetch_stage")
practice = load_lesson("pipeline_in_practice")


# --- 1. reading sources ---------------------------------------------------------------


def test_reading_sources_csv_handles_bom_quotes_and_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_bytes(b'\xef\xbb\xbfid,name\r\n1,"Lovelace, Ada"\r\n2,Lin\r\n')
    records = list(reading.read_any(path))
    assert [r.data for r in records] == [
        {"id": "1", "name": "Lovelace, Ada"},
        {"id": "2", "name": "Lin"},
    ]
    assert [r.origin for r in records] == ["a.csv:2", "a.csv:3"]  # "id" has no BOM prefix


@pytest.mark.parametrize(
    ("content", "message"),
    [("a,b\n1,2,3\n", "more value"), ("a,b\n1\n", "fewer values")],
)
def test_reading_sources_csv_rejects_ragged_rows(
    tmp_path: Path, content: str, message: str
) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(content)
    with pytest.raises(reading.SourceFormatError, match=message):
        list(reading.read_any(path))


def test_reading_sources_jsonl_skips_blanks_and_reports_bad_lines(tmp_path: Path) -> None:
    good = tmp_path / "g.jsonl"
    good.write_text('{"a": 1}\n\n{"a": 2}\n')
    assert [(r.line, r.data) for r in reading.read_any(good)] == [(1, {"a": 1}), (3, {"a": 2})]

    bad = tmp_path / "b.jsonl"
    bad.write_text('{"a": 1}\n{oops\n')
    with pytest.raises(reading.SourceFormatError, match="b.jsonl:2: invalid JSON"):
        list(reading.read_any(bad))

    not_object = tmp_path / "n.jsonl"
    not_object.write_text("[1, 2]\n")
    with pytest.raises(reading.SourceFormatError, match="expected an object"):
        list(reading.read_any(not_object))


def test_reading_sources_json_array_and_gzip(tmp_path: Path) -> None:
    array = tmp_path / "x.json"
    array.write_text('[{"a": 1}, {"a": 2}]')
    assert [r.data["a"] for r in reading.read_any(array)] == [1, 2]

    compressed = tmp_path / "x.jsonl.gz"
    with gzip.open(compressed, "wt") as handle:
        handle.write('{"a": 1}\n{"a": 2}\n')
    assert [r.data["a"] for r in reading.read_any(compressed)] == [1, 2]


def test_reading_sources_unknown_format(tmp_path: Path) -> None:
    with pytest.raises(reading.SourceFormatError, match="unsupported format '.xlsx'"):
        reading.read_any(tmp_path / "report.xlsx")


def test_reading_sources_readers_are_lazy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "big.jsonl"
    path.write_text("".join(f'{{"n": {i}}}\n' for i in range(10_000)))
    lines_parsed = 0
    real_loads = json.loads

    def counting_loads(text: str) -> Any:
        nonlocal lines_parsed
        lines_parsed += 1
        return real_loads(text)

    monkeypatch.setattr(reading.json, "loads", counting_loads)
    first = list(itertools.islice(reading.read_any(path), 3))
    assert [r.data["n"] for r in first] == [0, 1, 2]
    assert lines_parsed == 3  # not 10,000: nothing beyond what was asked for


def test_reading_sources_empty_csv_yields_nothing(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.write_text("")
    assert list(reading.read_any(path)) == []


# --- 2. validate and quarantine -------------------------------------------------------

VALID = {
    "transaction_id": "T-1001",
    "customer_id": "C1",
    "amount": "10.00",
    "currency": "EUR",
    "booked_on": "2026-11-30",
}


@pytest.mark.parametrize(
    ("change", "field", "expected"),
    [
        ({"amount": "12,50"}, "amount", Decimal("12.50")),
        ({"amount": "5"}, "amount", Decimal("5.00")),
        ({"currency": " eur "}, "currency", "EUR"),
        ({"currency": "£"}, "currency", "GBP"),
        ({"booked_on": "30/11/2026"}, "booked_on", date(2026, 11, 30)),
        ({"booked_on": "30.11.2026"}, "booked_on", date(2026, 11, 30)),
    ],
)
def test_validate_and_quarantine_accepts_common_variants(
    change: dict[str, str], field: str, expected: Any
) -> None:
    txn = validating.Transaction.model_validate(VALID | change)
    assert getattr(txn, field) == expected


@pytest.mark.parametrize(
    ("change", "field", "error_type"),
    [
        ({"amount": "1,234.56"}, "amount", "decimal_parsing"),  # ambiguous: refuse to guess
        ({"amount": "-1"}, "amount", "greater_than"),
        ({"amount": "1.005"}, "amount", "decimal_max_places"),
        ({"currency": "YEN"}, "currency", "literal_error"),
        ({"booked_on": "11/30/2026"}, "booked_on", "date_from_datetime_parsing"),  # US order: no
        ({"transaction_id": "X-1"}, "transaction_id", "string_pattern_mismatch"),
        ({"customer_id": ""}, "customer_id", "string_too_short"),
    ],
)
def test_validate_and_quarantine_rejects_bad_values(
    change: dict[str, str], field: str, error_type: str
) -> None:
    [result] = validating.validate_records([(VALID | change, "f.csv:2")])
    assert isinstance(result, validating.Rejected)
    assert {"field": field, "type": error_type} in [
        {"field": e["field"], "type": e["type"]} for e in result.errors
    ]
    assert result.origin == "f.csv:2"


def test_validate_and_quarantine_splits_stream_and_writes_dead_letters(tmp_path: Path) -> None:
    dead = tmp_path / "rejected.jsonl"
    quarantine = validating.Quarantine(dead, max_reject_rate=1.0)
    records = [
        (VALID, "f:1"),
        (VALID | {"amount": "x"}, "f:2"),
        (VALID | {"transaction_id": "T-2002"}, "f:3"),
    ]
    accepted = list(quarantine.filter(validating.validate_records(records)))

    assert [t.transaction_id for t in accepted] == ["T-1001", "T-2002"]
    [letter] = validating.read_dead_letters(dead)
    assert letter["origin"] == "f:2"
    assert letter["raw"]["amount"] == "x"  # the original, so it can be fixed and replayed
    assert letter["errors"][0]["field"] == "amount"
    assert (quarantine.report.accepted, quarantine.report.rejected) == (2, 1)


def test_validate_and_quarantine_error_budget(tmp_path: Path) -> None:
    bad = [(VALID | {"amount": "x"}, f"f:{i}") for i in range(10)]
    strict = validating.Quarantine(tmp_path / "r.jsonl", max_reject_rate=0.1, min_sample=5)
    with pytest.raises(validating.ErrorBudgetExceeded, match="5/5 records rejected"):
        list(strict.filter(validating.validate_records(bad)))

    # Below min_sample, the budget isn't judged yet:
    lenient = validating.Quarantine(tmp_path / "r2.jsonl", max_reject_rate=0.1, min_sample=50)
    assert list(lenient.filter(validating.validate_records(bad))) == []
    assert lenient.report.reject_rate == 1.0


def test_validate_and_quarantine_missing_dead_letter_file_is_empty(tmp_path: Path) -> None:
    assert validating.read_dead_letters(tmp_path / "nope.jsonl") == []


# --- 3. transform and enrich ----------------------------------------------------------


def txn(tid: str, amount: str = "10.00", currency: str = "EUR", merchant: str = "Shop") -> Any:
    return transforming.Txn(tid, "C1", merchant, Decimal(amount), currency, date(2026, 11, 30))


def test_transform_and_enrich_dedupe_keeps_first_and_counts() -> None:
    stats = transforming.StageStats()
    stage = transforming.dedupe(lambda t: t.transaction_id, stats)
    result = list(stage([txn("A", "1.00"), txn("B"), txn("A", "2.00")]))
    assert [(t.transaction_id, t.amount) for t in result] == [
        ("A", Decimal("1.00")),
        ("B", Decimal("10.00")),
    ]
    assert stats.counts["duplicates_dropped"] == 1


def test_transform_and_enrich_currency_conversion_flags_missing_rates() -> None:
    stage = transforming.convert_currency({"EUR": Decimal("1"), "USD": Decimal("0.92")})
    usd, jpy = list(stage([txn("A", "120.00", "USD"), txn("B", "100", "JPY")]))
    assert usd.amount_eur == Decimal("110.40")
    assert jpy.amount_eur is None
    assert jpy.flags == ("no_rate:JPY",)  # kept, flagged, never guessed


def test_transform_and_enrich_categorise_first_rule_wins_case_insensitively() -> None:
    stage = transforming.categorise({"coffee": "food", "air": "travel"})
    merchants = ["CORNER COFFEE", "Fly Air", "Hardware Store", "Airport Coffee"]
    categories = [
        t.category for t in stage(txn(str(i), merchant=m) for i, m in enumerate(merchants))
    ]
    assert categories == ["food", "travel", "other", "food"]


@pytest.mark.parametrize(
    ("size", "expected"),
    [(3, [[1, 2, 3], [4, 5, 6], [7]]), (7, [[1, 2, 3, 4, 5, 6, 7]]), (10, [[1, 2, 3, 4, 5, 6, 7]])],
)
def test_transform_and_enrich_chunked(size: int, expected: list[list[int]]) -> None:
    assert list(transforming.chunked(range(1, 8), size)) == expected


def test_transform_and_enrich_chunked_validates_and_handles_empty() -> None:
    assert list(transforming.chunked([], 3)) == []
    with pytest.raises(ValueError):
        list(transforming.chunked([1], 0))


def test_transform_and_enrich_pipeline_is_lazy_and_composes() -> None:
    pulled: list[str] = []

    def source() -> Any:
        for tid in ("A", "B", "C"):
            pulled.append(tid)
            yield txn(tid)

    stream = transforming.pipeline(source(), transforming.dedupe(lambda t: t.transaction_id))
    assert pulled == []  # nothing runs until the stream is iterated
    assert next(stream).transaction_id == "A"
    assert pulled == ["A"]


def test_transform_and_enrich_totals_and_determinism() -> None:
    def run() -> dict[str, Decimal]:
        stream = transforming.pipeline(
            transforming.sample_transactions(),
            transforming.dedupe(lambda t: t.transaction_id),
            transforming.convert_currency(transforming.RATES_TO_EUR),
            transforming.categorise(transforming.CATEGORY_RULES),
        )
        totals: dict[str, Decimal] = transforming.totals_by(stream, lambda t: t.category or "?")
        return totals

    first = run()
    assert first == {
        "food & drink": Decimal("9.70"),
        "software": Decimal("110.40"),
        "travel": Decimal("338.08"),
    }
    assert run() == first  # same input, same output


# --- 4. incremental and idempotent ----------------------------------------------------


def write_orders(path: Path, rows: list[dict[str, Any]]) -> Path:
    written: Path = loading.write_jsonl(path, rows)
    return written


def test_incremental_and_idempotent_upsert_inserts_then_updates(tmp_path: Path) -> None:
    conn = loading.connect(tmp_path / "db.sqlite")
    with conn:
        first = loading.upsert_orders(
            conn, [loading.order("A-1", "new", "t1") | {"source_file": "f"}]
        )
    with conn:
        second = loading.upsert_orders(
            conn, [loading.order("A-1", "shipped", "t2") | {"source_file": "f"}]
        )
    assert (first.inserted, second.updated) == (1, 1)
    assert loading.count_rows(conn) == 1
    assert conn.execute("SELECT status FROM orders").fetchone()["status"] == "shipped"
    conn.close()


def test_incremental_and_idempotent_rerun_skips_identical_content(tmp_path: Path) -> None:
    conn = loading.connect(tmp_path / "db.sqlite")
    manifest = loading.Manifest(tmp_path / "manifest.json")
    rows = [loading.order("A-1", "new", "t1"), loading.order("A-2", "new", "t1")]
    original = write_orders(tmp_path / "day1.jsonl", rows)
    renamed_copy = write_orders(tmp_path / "copy.jsonl", rows)

    assert loading.load_file(conn, manifest, original).status == "loaded"
    assert loading.load_file(conn, manifest, original).status == "skipped"
    assert loading.load_file(conn, manifest, renamed_copy).status == "skipped"  # content hash
    assert loading.count_rows(conn) == 2
    conn.close()


def test_incremental_and_idempotent_failed_file_leaves_nothing(tmp_path: Path) -> None:
    conn = loading.connect(tmp_path / "db.sqlite")
    manifest = loading.Manifest(tmp_path / "manifest.json")
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(loading.order("A-9", "new", "t")) + "\n" + '{"order_id": "A-10"}\n')
    with pytest.raises(sqlite3.ProgrammingError):
        loading.load_file(conn, manifest, bad)
    assert loading.count_rows(conn) == 0  # A-9 was rolled back with the rest of the file
    assert manifest.load() == {}  # and the file is NOT marked as done
    conn.close()


def test_incremental_and_idempotent_atomic_write_leaves_old_file_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "state.json"
    loading.atomic_write_text(target, "old")

    def crash(*args: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(loading.os, "replace", crash)
    with pytest.raises(OSError):
        loading.atomic_write_text(target, "new")
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]  # temp file cleaned up


def test_incremental_and_idempotent_fingerprint_is_content_based(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a.write_text("same")
    b.write_text("same")
    c.write_text("different")
    assert loading.file_fingerprint(a) == loading.file_fingerprint(b) != loading.file_fingerprint(c)


def test_incremental_and_idempotent_watermark_advances_only_on_success(tmp_path: Path) -> None:
    path = tmp_path / "watermark.txt"
    rows = [
        loading.order("A", "x", "2026-01-01T00:00"),
        loading.order("B", "x", "2026-01-02T00:00"),
    ]
    with loading.advancing_watermark(path) as seen:
        seen.extend(
            r["updated_at"] for r in loading.changed_since(rows, loading.read_watermark(path))
        )
    assert loading.read_watermark(path) == "2026-01-02T00:00"
    assert list(loading.changed_since(rows, loading.read_watermark(path))) == []

    newer = [*rows, loading.order("C", "x", "2026-01-03T00:00")]
    with pytest.raises(RuntimeError), loading.advancing_watermark(path) as seen:
        seen.extend(
            r["updated_at"] for r in loading.changed_since(newer, loading.read_watermark(path))
        )
        raise RuntimeError("load failed")
    assert loading.read_watermark(path) == "2026-01-02T00:00"  # not advanced: C will be retried


# --- 5. async fetch stage -------------------------------------------------------------


async def no_sleep(_seconds: float) -> None:
    return None


async def run_ingest(api: Any, **kwargs: Any) -> tuple[Any, Any]:
    sink = fetching.ListSink()
    async with httpx.AsyncClient(
        base_url="https://s.test", transport=httpx.MockTransport(api)
    ) as client:
        report = await fetching.ingest(client, sink, sleep=no_sleep, **kwargs)
    return report, sink


async def test_async_fetch_stage_loads_everything_and_accounts_for_each_id() -> None:
    api = fetching.FakeSupplierApi(product_count=120)
    report, sink = await run_ingest(api, workers=4, batch_size=10)
    counts = report.counts
    assert counts["listed"] == 120
    assert counts["loaded"] + counts["gone"] + counts["failed"] == 120  # nothing lost
    assert (counts["gone"], counts["failed"]) == (2, 1)  # P-0007/P-0042 deleted; P-0099 always 503
    assert list(report.failures) == ["P-0099"]
    assert "P-0003" not in report.failures  # it recovered on its 3rd attempt
    assert api.calls["P-0003"] == 3
    assert len({p.id for p in sink.rows}) == len(sink.rows) == counts["loaded"]


async def test_async_fetch_stage_batches_writes() -> None:
    _, sink = await run_ingest(
        fetching.FakeSupplierApi(product_count=23, deleted=frozenset(), flaky={}), batch_size=10
    )
    assert sink.batch_sizes == [10, 10, 3]


async def test_async_fetch_stage_limits_hold() -> None:
    api = fetching.FakeSupplierApi(product_count=100, flaky={})
    report, _ = await run_ingest(api, workers=3, queue_size=4)
    assert api.peak_in_flight <= 3 + 1  # 3 workers + the lister
    assert max(report.peak_queue_sizes.values()) <= 4  # bounded queues never overflow


async def test_async_fetch_stage_slow_sink_applies_backpressure() -> None:
    api = fetching.FakeSupplierApi(product_count=50, flaky={}, latency=0)

    class SlowSink(fetching.ListSink):  # type: ignore[misc, name-defined]
        async def __call__(self, batch: list[Any]) -> None:
            await asyncio.sleep(0.005)
            await super().__call__(batch)

    sink = SlowSink()
    async with httpx.AsyncClient(
        base_url="https://s.test", transport=httpx.MockTransport(api)
    ) as client:
        report = await fetching.ingest(
            client, sink, workers=4, queue_size=3, batch_size=5, sleep=no_sleep
        )
    assert report.counts["loaded"] == 48
    assert report.peak_queue_sizes["products"] <= 3


async def test_async_fetch_stage_pagination_is_lazy() -> None:
    api = fetching.FakeSupplierApi(product_count=500)
    async with httpx.AsyncClient(
        base_url="https://s.test", transport=httpx.MockTransport(api)
    ) as client:
        ids = fetching.list_ids(client, page_size=50)
        first = [await anext(ids) for _ in range(3)]
        await ids.aclose()
    assert first == ["P-0001", "P-0002", "P-0003"]
    assert api.calls == {}  # no detail requests, and only one page was listed


async def test_async_fetch_stage_validates_arguments() -> None:
    with pytest.raises(ValueError):
        await run_ingest(fetching.FakeSupplierApi(), workers=0)


# --- 6. pipeline in practice ----------------------------------------------------------


def make_config(tmp_path: Path, **kwargs: Any) -> Any:
    config = practice.PipelineConfig(tmp_path, **kwargs)
    config.ensure_folders()
    return config


def drop(config: Any, name: str, text: str, mtime: int = 1_800_000_000) -> Path:
    path: Path = config.inbox / name
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


HEADER = "payment_id,partner,amount,currency,paid_on\n"


def warehouse(config: Any) -> dict[str, tuple[str, str]]:
    conn = sqlite3.connect(config.database)
    rows = conn.execute("SELECT payment_id, amount, amount_eur FROM payments").fetchall()
    conn.close()
    return {pid: (amount, eur) for pid, amount, eur in rows}


def test_pipeline_in_practice_loads_converts_and_archives(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    drop(
        config,
        "a.csv",
        HEADER + 'P-0001,acme,10.00,USD,2026-11-30\nP-0002,acme,"5,50",eur,2026-11-30\n',
    )
    run = practice.run_pipeline(config)

    assert [(f.file, f.status, f.loaded) for f in run.files] == [("a.csv", "loaded", 2)]
    assert warehouse(config) == {"P-0001": ("10.00", "9.20"), "P-0002": ("5.50", "5.50")}
    assert (config.archive / "a.csv").exists() and not (config.inbox / "a.csv").exists()
    assert run.ok


def test_pipeline_in_practice_every_row_is_accounted_for(tmp_path: Path) -> None:
    config = make_config(tmp_path, max_reject_rate=0.9)
    rows = [
        "P-0001,acme,10.00,EUR,2026-11-30",
        "P-0001,acme,10.00,EUR,2026-11-30",  # duplicate in file
        "P-0002,acme,-1,EUR,2026-11-30",  # invalid
        "P-0003,acme,1.00,JPY,2026-11-30",  # no rate
        "P-0004,acme,2.00,GBP,2026-11-30",
    ]
    drop(config, "a.csv", HEADER + "\n".join(rows) + "\n")
    [report] = practice.run_pipeline(config).files

    assert (report.rows_read, report.loaded, report.rejected, report.duplicates_in_file) == (
        5,
        2,
        2,
        1,
    )
    assert report.reconciles()
    quarantined = [
        json.loads(line)
        for line in (config.quarantine / "a.csv.rejected.jsonl").read_text().splitlines()
    ]
    assert [q["origin"] for q in quarantined] == ["a.csv:4", "a.csv:5"]
    assert report.rejection_types == {"amount:greater_than": 1, "currency:no_rate": 1}


def test_pipeline_in_practice_is_idempotent(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    content = HEADER + "P-0001,acme,10.00,EUR,2026-11-30\n"
    drop(config, "a.csv", content)
    practice.run_pipeline(config)
    before = warehouse(config)

    drop(config, "a_resent.csv", content)  # same bytes, different name
    second = practice.run_pipeline(config)
    assert [f.status for f in second.files] == ["duplicate"]
    assert warehouse(config) == before
    assert (config.archive / "a_resent.csv.duplicate").exists()


def test_pipeline_in_practice_broken_file_fails_without_partial_load(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    drop(
        config,
        "a.csv",
        HEADER + "P-0001,acme,10.00,EUR,2026-11-30\nP-0002,acme,1,50,EUR,2026-11-30\n",
    )
    [report] = practice.run_pipeline(config).files

    assert report.status == "failed" and "wrong number of columns" in report.error
    assert warehouse(config) == {}  # P-0001 was rolled back
    assert (config.failed / "a.csv").exists()
    assert list(config.quarantine.iterdir()) == []  # no empty quarantine file
    assert practice.load_manifest(config.manifest) == {}  # so a fixed file can be retried


def test_pipeline_in_practice_error_budget_rolls_back_the_file(tmp_path: Path) -> None:
    config = make_config(tmp_path, max_reject_rate=0.2, min_sample=5)
    rows = ["P-0001,acme,10.00,EUR,2026-11-30"] + [
        f"P-00{i}2,acme,oops,EUR,2026-11-30" for i in range(1, 5)
    ]
    drop(config, "a.csv", HEADER + "\n".join(rows) + "\n")
    [report] = practice.run_pipeline(config).files

    assert report.status == "failed" and "ErrorBudgetExceeded" in report.error
    assert warehouse(config) == {}
    assert (config.quarantine / "a.csv.rejected.jsonl").exists()  # kept: it explains the failure


def test_pipeline_in_practice_later_files_win_and_order_is_by_age(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    drop(config, "z_old.csv", HEADER + "P-0001,acme,1.00,EUR,2026-11-29\n", mtime=1_800_000_000)
    drop(config, "a_new.csv", HEADER + "P-0001,acme,2.00,EUR,2026-11-30\n", mtime=1_800_000_100)
    run = practice.run_pipeline(config)
    assert [f.file for f in run.files] == ["z_old.csv", "a_new.csv"]  # by age, not by name
    assert warehouse(config)["P-0001"] == ("2.00", "2.00")
    assert [(f.inserted, f.updated) for f in run.files] == [(1, 0), (0, 1)]


def test_pipeline_in_practice_writes_a_run_report(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    drop(
        config,
        "a.jsonl",
        '{"payment_id": "P-0001", "partner": "x", "amount": "1.00", "currency": "EUR", "paid_on": "2026-11-30"}\n',
    )
    practice.run_pipeline(config)
    practice.run_pipeline(config)  # an empty run still reports
    reports = sorted(config.reports.iterdir())
    assert len(reports) == 2
    contents = [json.loads(r.read_text()) for r in reports]
    [first] = [c for c in contents if c["files"]]  # the run that had a file to load
    [empty] = [c for c in contents if not c["files"]]
    assert empty["ok"] is True and empty["totals"]["loaded"] == 0
    assert first["ok"] is True
    assert first["totals"]["loaded"] == 1
    assert first["files"][0]["file"] == "a.jsonl"


def test_pipeline_in_practice_cli_runs_on_a_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = make_config(tmp_path)
    drop(config, "a.csv", HEADER + "P-0001,acme,1.00,EUR,2026-11-30\n")
    practice.main(["--base-dir", str(tmp_path)])
    assert "a.csv" in capsys.readouterr().out
    assert "P-0001" in warehouse(config)


# --- every lesson's demo runs ---------------------------------------------------------


@pytest.mark.parametrize(
    "lesson", [reading, validating, transforming, loading], ids=lambda m: m.__name__
)
def test_lesson_demo_runs(lesson: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    lesson.main()
    assert capsys.readouterr().out.strip()


async def test_lesson_demo_runs_async_fetch_stage(capsys: pytest.CaptureFixture[str]) -> None:
    await fetching.main()
    assert "loaded" in capsys.readouterr().out


def test_lesson_demo_runs_pipeline_in_practice(capsys: pytest.CaptureFixture[str]) -> None:
    practice.main([])
    assert "warehouse:" in capsys.readouterr().out
