"""
Lesson 5 — An Async Fetch Stage: Ingesting from a Paginated API with a Staged Pipeline
=======================================================================================

Module 09_data_ingestion_pipeline · Lesson 5 of 6 · Previous: incremental_and_idempotent.py · Next: pipeline_in_practice.py

Not all data arrives as files. A common job: "copy every product from the supplier's
API into our database each night". The API lists product IDs page by page, and each
product's details need one more request. 2,000 products one at a time at 100 ms each
is over 3 minutes; with 8 concurrent requests it's about 25 seconds.

This lesson builds that as a **staged async pipeline** (module 06) where each stage runs
concurrently and stages are connected by **bounded queues**::

    [ list pages ] ──ids──► [ queue ] ──► [ N detail workers ] ──products──► [ queue ] ──► [ batch writer ]
      (1 task)              (maxsize)      (retries, 404s)                   (maxsize)      (1 task, sink)

Bounded queues give **backpressure** automatically: if the writer is slow, its queue
fills, the workers wait, their queue fills, and the lister stops fetching pages. Memory
stays flat no matter how big the catalogue is.

What you will learn
-------------------
- An **async generator** for cursor pagination (``async for product_id in list_ids(...)``).
- Wiring stages with ``asyncio.Queue(maxsize=...)`` inside a ``TaskGroup``.
- **Shutting down with sentinels**: the lister sends one ``DONE`` per worker; the writer
  stops after hearing ``DONE`` from every worker. (Module 06 used ``join()`` + cancel;
  sentinels suit multi-stage pipelines, where each stage must flush before stopping.)
- Per-item resilience: retry transient errors (tenacity, module 07), count a 404 as
  "gone" rather than an error, and record a persistent failure without stopping the run.
- Batching writes to the sink (one call per 25 products, not one per product).
- A report with counts, peak concurrency, and the largest queue size, to prove the
  limits held.

Key concepts
------------
staged pipeline · async generator · bounded queue · backpressure · worker pool ·
sentinel shutdown · per-item error handling · batch writes · throughput vs concurrency

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 06_asyncio_concurrency (Queue, TaskGroup).
  07_api_clients_resilience (httpx.AsyncClient, tenacity, MockTransport).
- httpx and tenacity (project dependencies). Nothing extra to install.

How to run
----------
::

    python src/lpe/modules/09_data_ingestion_pipeline/src/async_fetch_stage.py

How to test
-----------
::

    python -m pytest tests/modules/test_09_data_ingestion_pipeline.py -k async_fetch_stage

Try it yourself
---------------
1. Run the demo with ``workers=1`` and ``workers=16``. When do more workers stop helping?
   (Hint: the fake API has ``max_in_flight`` capacity; real APIs have rate limits.)
2. Make the sink slow (``await asyncio.sleep(0.05)`` per batch) and watch
   ``peak_queue_sizes``: which queue fills up first?
3. Add a third stage between workers and writer that drops products whose price
   didn't change since the last run (keep last prices in a dict).

Further reading
---------------
- asyncio queues:        https://docs.python.org/3/library/asyncio-queue.html
- PEP 525, async generators: https://peps.python.org/pep-0525/
- Armin Ronacher, "I'm not feeling the async pressure" (backpressure):
  https://lucumr.pocoo.org/2020/1/1/async-pressure/
- Little's law (throughput = concurrency / latency): https://en.wikipedia.org/wiki/Little%27s_law
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

import httpx
from pydantic import BaseModel
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

# ======================================================================================
# The data and the API client functions
# ======================================================================================


class Product(BaseModel):
    id: str
    name: str
    price: Decimal


class TransientError(Exception):
    pass


async def list_ids(client: httpx.AsyncClient, page_size: int = 50) -> AsyncIterator[str]:
    """Yields product IDs; the next page is requested only when the current one is used up."""
    cursor: str | None = None
    while True:
        params = {"limit": str(page_size)} | ({"cursor": cursor} if cursor else {})
        response = await client.get("/products", params=params)
        response.raise_for_status()
        page = response.json()
        for item in page["items"]:
            yield item["id"]
        cursor = page.get("next_cursor")
        if not cursor:
            return


async def fetch_product(
    client: httpx.AsyncClient,
    product_id: str,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Product | None:
    """Returns the product, or None if it was deleted (404). Retries transient failures."""
    async for attempt in AsyncRetrying(
        retry=retry_if_exception(lambda e: isinstance(e, TransientError | httpx.TransportError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.01, max=0.1),
        sleep=sleep,
        reraise=True,
    ):
        with attempt:
            response = await client.get(f"/products/{product_id}")
            if response.status_code == 404:
                return None
            if response.status_code in (429, 502, 503, 504):
                raise TransientError(f"{product_id}: HTTP {response.status_code}")
            response.raise_for_status()
            return Product.model_validate_json(response.content)
    raise AssertionError("unreachable")


# ======================================================================================
# The staged pipeline
# ======================================================================================

DONE: Final = object()  # sentinel: "no more items from this producer"
Sink = Callable[[list[Product]], Awaitable[None]]


@dataclass
class IngestReport:
    counts: Counter[str] = field(default_factory=Counter)  # listed, loaded, gone, failed, batches
    failures: dict[str, str] = field(default_factory=dict)
    peak_queue_sizes: dict[str, int] = field(default_factory=lambda: {"ids": 0, "products": 0})


class IngestRun:
    """One run of the pipeline. Each stage is a method; ``run`` wires them together."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        sink: Sink,
        workers: int,
        queue_size: int,
        batch_size: int,
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self.client, self.sink, self.sleep = client, sink, sleep
        self.workers, self.batch_size = workers, batch_size
        self.ids: asyncio.Queue[object] = asyncio.Queue(maxsize=queue_size)
        self.products: asyncio.Queue[object] = asyncio.Queue(maxsize=queue_size)
        self.report = IngestReport()

    def _note_size(self, name: str, queue: asyncio.Queue[object]) -> None:
        self.report.peak_queue_sizes[name] = max(self.report.peak_queue_sizes[name], queue.qsize())

    async def lister(self) -> None:
        async for product_id in list_ids(self.client):
            await self.ids.put(product_id)  # waits while the queue is full: backpressure
            self._note_size("ids", self.ids)
            self.report.counts["listed"] += 1
        for _ in range(self.workers):
            await self.ids.put(DONE)  # one sentinel per worker, so each one stops

    async def worker(self) -> None:
        while (product_id := await self.ids.get()) is not DONE:
            assert isinstance(product_id, str)
            try:
                product = await fetch_product(self.client, product_id, self.sleep)
            except (TransientError, httpx.HTTPError) as err:  # still failing after retries
                self.report.counts["failed"] += 1
                self.report.failures[product_id] = str(err)
                continue
            if product is None:
                self.report.counts["gone"] += 1
                continue
            await self.products.put(product)
            self._note_size("products", self.products)
        await self.products.put(DONE)  # tell the writer this worker is finished

    async def _flush(self, batch: list[Product]) -> None:
        await self.sink(batch)
        self.report.counts["batches"] += 1
        self.report.counts["loaded"] += len(batch)

    async def writer(self) -> None:
        batch: list[Product] = []
        finished_workers = 0
        while finished_workers < self.workers:
            item = await self.products.get()
            if item is DONE:
                finished_workers += 1
                continue
            assert isinstance(item, Product)
            batch.append(item)
            if len(batch) >= self.batch_size:
                await self._flush(batch)
                batch = []
        if batch:  # the last, partial batch
            await self._flush(batch)

    async def run(self) -> IngestReport:
        async with asyncio.TaskGroup() as tg:  # if any stage crashes, all are cancelled
            tg.create_task(self.lister())
            for _ in range(self.workers):
                tg.create_task(self.worker())
            tg.create_task(self.writer())
        return self.report


async def ingest(
    client: httpx.AsyncClient,
    sink: Sink,
    *,
    workers: int = 4,
    queue_size: int = 10,
    batch_size: int = 25,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> IngestReport:
    if workers < 1 or queue_size < 1 or batch_size < 1:
        raise ValueError("workers, queue_size and batch_size must all be at least 1")
    return await IngestRun(client, sink, workers, queue_size, batch_size, sleep).run()


# ======================================================================================
# A fake supplier API (async MockTransport handler) and a fake sink
# ======================================================================================


@dataclass
class FakeSupplierApi:
    product_count: int = 120
    deleted: frozenset[str] = frozenset({"P-0007", "P-0042"})  # listed, but 404 on detail
    flaky: dict[str, int] = field(
        default_factory=lambda: {"P-0003": 2, "P-0099": 99}
    )  # failures first
    latency: float = 0.002
    calls: Counter[str] = field(default_factory=Counter)
    in_flight: int = 0
    peak_in_flight: int = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.latency)
            path = request.url.path
            if path == "/products":
                start = int(request.url.params.get("cursor", "0"))
                limit = int(request.url.params.get("limit", "50"))
                end = min(start + limit, self.product_count)
                items = [{"id": f"P-{i:04d}"} for i in range(start + 1, end + 1)]
                return httpx.Response(
                    200,
                    json={
                        "items": items,
                        "next_cursor": str(end) if end < self.product_count else None,
                    },
                )
            product_id = path.rsplit("/", 1)[1]
            self.calls[product_id] += 1
            if product_id in self.deleted:
                return httpx.Response(404)
            if self.calls[product_id] <= self.flaky.get(product_id, 0):
                return httpx.Response(503)
            number = int(product_id.split("-")[1])
            return httpx.Response(
                200,
                json={
                    "id": product_id,
                    "name": f"Product {number}",
                    "price": f"{number % 50 + 0.99:.2f}",
                },
            )
        finally:
            self.in_flight -= 1


@dataclass
class ListSink:
    rows: list[Product] = field(default_factory=list)
    batch_sizes: list[int] = field(default_factory=list)

    async def __call__(self, batch: list[Product]) -> None:
        await asyncio.sleep(0)  # e.g. an executemany() into the database
        self.rows.extend(batch)
        self.batch_sizes.append(len(batch))


async def main() -> None:
    api, sink = FakeSupplierApi(), ListSink()
    async with httpx.AsyncClient(
        base_url="https://supplier.example.test", transport=httpx.MockTransport(api)
    ) as client:
        loop = asyncio.get_running_loop()
        start = loop.time()
        report = await ingest(client, sink, workers=8, queue_size=10, batch_size=25)
        elapsed = loop.time() - start

    print(f"ingested in {elapsed:.2f}s:", dict(report.counts))
    print("failures:", report.failures)
    print("batch sizes:", sink.batch_sizes)
    print(
        f"peak requests in flight: {api.peak_in_flight} | peak queue sizes: {report.peak_queue_sizes} (maxsize 10)"
    )
    print(
        "P-0003 needed", api.calls["P-0003"], "attempts; first rows:", [p.id for p in sink.rows[:3]]
    )


if __name__ == "__main__":
    asyncio.run(main())
