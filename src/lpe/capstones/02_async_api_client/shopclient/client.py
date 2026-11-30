"""Milestones 2–5: the async client.

Every call goes through one method, ``_request``, which applies, in this order::

    breaker.check() -> rate limiter -> HTTP request (timeout) -> map status to an error
         ^                                                              |
         └──────────── retry transient errors (Retry-After aware) <─────┘

so each feature lives in one place and every endpoint gets all of them.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from lpe.common.logging import get_logger
from lpe.common.retry import RetryPolicy
from lpe.common.time import Clock, SystemClock

from .errors import (
    CircuitOpen,
    InvalidRequest,
    InvalidResponse,
    NotFound,
    RateLimited,
    ServerError,
    ShopError,
    TransportError,
    Unauthorized,
)
from .models import Page, Product, ProductIn
from .resilience import CircuitBreaker, Sleep, TokenBucket

log = get_logger(component="shopclient")
M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class ClientConfig:
    base_url: str
    api_key: str
    timeout: float = 5.0
    max_attempts: int = 3
    base_delay: float = 0.2
    max_delay: float = 5.0
    rate_limit: float | None = None  # requests per second; None = unlimited
    burst: int = 5
    breaker_threshold: int = 5
    breaker_reset_after: float = 30.0
    max_concurrency: int = 10
    user_agent: str = "shopclient/1.0"


@dataclass
class ClientStats:
    requests: int = 0  # HTTP requests actually sent
    retries: int = 0
    rate_limit_waits: int = 0
    breaker_rejections: int = 0


def _parse_retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _error_for(response: httpx.Response) -> ShopError:
    status = response.status_code
    try:
        detail: Any = response.json().get("detail", response.text)
    except (ValueError, AttributeError):
        detail = response.text
    where = f"{response.request.method} {response.request.url.path}"
    if status == 401:
        return Unauthorized(f"{where}: {detail}")
    if status == 404:
        return NotFound(f"{where}: {detail}")
    if status == 422:
        return InvalidRequest(
            f"{where}: invalid request",
            errors=detail if isinstance(detail, list) else [{"msg": str(detail)}],
        )
    if status == 429:
        return RateLimited(
            f"{where}: rate limited",
            retry_after=_parse_retry_after(response.headers.get("Retry-After")),
        )
    if status >= 500:
        return ServerError(f"{where}: HTTP {status}")
    return ShopError(f"{where}: unexpected HTTP {status}")


class AsyncShopClient:
    def __init__(
        self,
        config: ClientConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        sleep: Sleep = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        self._clock = clock or SystemClock()
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._http = httpx.AsyncClient(
            base_url=config.base_url,
            timeout=config.timeout,
            transport=transport,
            headers={
                "Authorization": f"Bearer {config.api_key}",
                "User-Agent": config.user_agent,
                "Accept": "application/json",
            },
        )
        self._policy = RetryPolicy(
            attempts=config.max_attempts, base_delay=config.base_delay, max_delay=config.max_delay
        )
        self._bucket = (
            TokenBucket(config.rate_limit, config.burst, self._clock, sleep)
            if config.rate_limit
            else None
        )
        self.breaker = CircuitBreaker(
            config.breaker_threshold, config.breaker_reset_after, self._clock
        )
        self._semaphore = asyncio.Semaphore(config.max_concurrency)
        self.stats = ClientStats()

    # --- lifecycle ---------------------------------------------------------------------

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    # --- the one place every request goes through ---------------------------------------

    async def _send_once(
        self, method: str, path: str, headers: dict[str, str], **kwargs: Any
    ) -> httpx.Response:
        self.breaker.check()  # raises CircuitOpen (not retryable) when open
        if self._bucket is not None:
            waits_before = self._bucket.waits
            await self._bucket.acquire()
            self.stats.rate_limit_waits += self._bucket.waits - waits_before
        self.stats.requests += 1
        try:
            async with self._semaphore:
                response = await self._http.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as err:
            self.breaker.record_failure()
            raise TransportError(f"{method} {path}: timed out") from err
        except httpx.TransportError as err:
            self.breaker.record_failure()
            raise TransportError(f"{method} {path}: {type(err).__name__}") from err
        if response.status_code >= 500 or response.status_code == 429:
            self.breaker.record_failure()
        else:
            self.breaker.record_success()  # the API is healthy, even if it said 404 or 422
        if response.is_error:
            raise _error_for(response)
        return response

    async def _request(
        self, method: str, path: str, *, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        """Retries transient errors. Uses the server's Retry-After when it sends one, which
        is why this loop is written out instead of calling lpe.common.retry.aretry_call."""
        headers = {"X-Request-ID": uuid.uuid4().hex, **(headers or {})}  # same ID on every retry
        delays = self._policy.delays(self._rng)
        attempt = 1
        while True:
            try:
                return await self._send_once(method, path, headers, **kwargs)
            except ShopError as err:
                delay = next(delays, None)
                if delay is None or not self._policy.should_retry(err):
                    if isinstance(err, CircuitOpen):
                        self.stats.breaker_rejections += 1
                    raise
                if isinstance(err, RateLimited) and err.retry_after is not None:
                    delay = min(err.retry_after, self.config.max_delay)
                self.stats.retries += 1
                log.warning(
                    "request_retry",
                    method=method,
                    path=path,
                    attempt=attempt,
                    error=err.code,
                    delay=round(delay, 3),
                )
                await self._sleep(delay)
                attempt += 1

    @staticmethod
    def _parse(model: type[M], response: httpx.Response) -> M:
        try:
            return model.model_validate_json(response.content)
        except ValidationError as err:
            where = response.request.url.path
            raise InvalidResponse(
                f"{where}: unexpected response ({err.error_count()} errors)"
            ) from err

    # --- the API --------------------------------------------------------------------------

    async def get_product(self, product_id: str) -> Product:
        product: Product = self._parse(
            Product, await self._request("GET", f"/v1/products/{product_id}")
        )
        return product

    async def create_product(
        self, data: ProductIn, *, idempotency_key: str | None = None
    ) -> Product:
        """Safe to retry: the same Idempotency-Key is sent on every attempt, so the server
        never creates the product twice (module 07 lesson 3)."""
        key = idempotency_key or uuid.uuid4().hex
        response = await self._request(
            "POST", "/v1/products", json=data.to_json(), headers={"Idempotency-Key": key}
        )
        return self._parse(Product, response)

    async def list_products(self, *, limit: int = 50, cursor: str | None = None) -> Page:
        params: dict[str, str | int] = {"limit": limit} | ({"cursor": cursor} if cursor else {})
        return self._parse(Page, await self._request("GET", "/v1/products", params=params))

    async def iter_products(self, *, limit: int = 50) -> AsyncIterator[Product]:
        """Every product, fetching the next page only when the current one is used up."""
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            page = await self.list_products(limit=limit, cursor=cursor)
            for product in page.items:
                yield product
            if page.next_cursor is None:
                return
            if page.next_cursor in seen:
                raise InvalidResponse(f"pagination loop: cursor {page.next_cursor!r} repeated")
            seen.add(page.next_cursor)
            cursor = page.next_cursor

    async def get_many(self, product_ids: Sequence[str]) -> list[Product | ShopError]:
        """Fetch concurrently (at most ``max_concurrency`` at once). Results are in the same
        order as ``product_ids``; a failure is returned in its slot instead of raised."""

        async def one(product_id: str) -> Product | ShopError:
            try:
                return await self.get_product(product_id)
            except ShopError as err:
                return err

        async with asyncio.TaskGroup() as tg:
            tasks = [tg.create_task(one(pid)) for pid in product_ids]
        return [task.result() for task in tasks]
