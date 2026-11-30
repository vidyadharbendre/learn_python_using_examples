"""
Lesson 5 — Async Endpoints, Calling Upstream APIs, and Background Tasks
=======================================================================

Module 08_fastapi_service · Lesson 5 of 6 · Previous: routers_and_structure.py · Next: service_in_practice.py

FastAPI runs on an event loop (module 06). How you write an endpoint decides where it
runs:

- ``async def`` endpoints run **on the event loop**. Perfect for awaiting I/O (an HTTP
  call, a database query), and disastrous if they block (``time.sleep``, ``requests.get``,
  heavy CPU): every other request waits.
- Plain ``def`` endpoints run **in a thread pool**, so blocking code there doesn't freeze
  the loop. Use them for blocking libraries.

Many endpoints call other services. This lesson's ``/weather`` endpoint calls an
upstream API with a shared ``httpx.AsyncClient`` (created in the lifespan, module 07) and
translates upstream failures into the right gateway errors. Finally, ``BackgroundTasks``
lets an endpoint respond **now** and finish non-critical work (an email) just after.

What you will learn
-------------------
- ``async def`` vs ``def`` endpoints, made visible: which thread ran each request.
- One ``httpx.AsyncClient`` per app (connection pooling), opened and closed in the
  lifespan, injected through a dependency, and **replaceable in tests** via the factory.
- Fanning out concurrent upstream calls with ``asyncio.gather`` inside an endpoint.
- Mapping upstream problems to gateway status codes: **502 Bad Gateway** (upstream broke
  or answered garbage), **504 Gateway Timeout** (upstream too slow), and passing a 404
  through as *your* 404.
- ``BackgroundTasks``: return ``202 Accepted`` immediately; the task runs after the
  response is sent. And its limits: no retries, lost on restart (use a queue for those).

Key concepts
------------
async vs sync endpoints · thread pool · event loop blocking · upstream client · gateway
errors (502/504) · fan-out · BackgroundTasks · 202 Accepted

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 06_asyncio_concurrency. 07 lessons 1, 5.
- The fastapi extra: ``pip install -e ".[dev,fastapi]"``.

How to run
----------
::

    python src/lpe/modules/08_fastapi_service/src/async_endpoints_and_background.py
    python src/lpe/modules/08_fastapi_service/src/async_endpoints_and_background.py --serve

How to test
-----------
::

    python -m pytest tests/modules/test_08_fastapi_service.py -k async_endpoints

Try it yourself
---------------
1. Add ``time.sleep(1)`` to ``where_sync`` and then to ``where_async``. Call each 5 times
   concurrently against ``--serve`` (e.g. with ``asyncio.gather`` and an ``httpx.AsyncClient``).
   Which version takes ~1 s and which ~5 s, and why?
2. Wrap the upstream call with lesson 07's retry policy (transient errors only).
3. Make the welcome email fail. What does the client see? (Nothing: it already got its
   202.) How would you make sure failed emails are retried?

Further reading
---------------
- Concurrency and async/await in FastAPI: https://fastapi.tiangolo.com/async/
- Background tasks:     https://fastapi.tiangolo.com/tutorial/background-tasks/
- Lifespan + shared clients: https://fastapi.tiangolo.com/advanced/events/
- MDN, 502 / 504 status codes: https://developer.mozilla.org/docs/Web/HTTP/Status/502
"""

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, ValidationError

# ======================================================================================
# The upstream API we depend on, wrapped in a small client (07 lesson 2, condensed)
# ======================================================================================


class Weather(BaseModel):
    city: str
    temperature_c: float
    condition: str


class UpstreamTimeout(Exception):
    pass


class UpstreamUnavailable(Exception):
    pass


class CityNotFound(Exception):
    pass


class WeatherUpstream:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def current(self, city: str) -> Weather:
        try:
            response = await self._http.get(f"/current/{city}")
        except httpx.TimeoutException as err:
            raise UpstreamTimeout(f"weather service timed out for {city!r}") from err
        except httpx.TransportError as err:
            raise UpstreamUnavailable(f"weather service unreachable: {type(err).__name__}") from err
        if response.status_code == 404:
            raise CityNotFound(city)
        if response.is_error:
            raise UpstreamUnavailable(f"weather service answered {response.status_code}")
        try:
            return Weather.model_validate_json(response.content)
        except ValidationError as err:
            raise UpstreamUnavailable("weather service sent an unexpected response") from err


def get_upstream(request: Request) -> WeatherUpstream:
    upstream: WeatherUpstream = request.app.state.weather
    return upstream


UpstreamDep = Annotated[WeatherUpstream, Depends(get_upstream)]

# ======================================================================================
# Background work: an outbox the welcome email is "sent" to
# ======================================================================================


@dataclass
class Outbox:
    sent: list[str] = field(default_factory=list)

    async def send_welcome(self, email: str, name: str) -> None:
        await asyncio.sleep(0)  # pretend to talk to an email provider
        self.sent.append(f"to {email}: Welcome, {name}!")


class Signup(BaseModel):
    name: str = Field(min_length=1)
    # A simple pattern, as in lesson 2. (pydantic's EmailStr needs the extra email-validator package.)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_outbox(request: Request) -> Outbox:
    outbox: Outbox = request.app.state.outbox
    return outbox


# ======================================================================================
# The app factory: the upstream transport is injectable, so tests never hit the network
# ======================================================================================


def create_app(
    upstream_transport: httpx.AsyncBaseTransport | None = None, outbox: Outbox | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        async with httpx.AsyncClient(
            base_url="https://weather.example.test",
            timeout=httpx.Timeout(2.0),
            transport=upstream_transport,
        ) as http:  # ONE client for the whole app: its connection pool is reused
            app.state.weather = WeatherUpstream(http)
            app.state.outbox = outbox or Outbox()
            yield
        # leaving `async with` closes the client at shutdown

    app = FastAPI(title="Weather gateway", lifespan=lifespan)

    @app.get("/where/async")
    async def where_async() -> dict[str, str]:
        return {"kind": "async def", "thread": threading.current_thread().name}

    @app.get("/where/sync")
    def where_sync() -> dict[str, str]:
        return {"kind": "def", "thread": threading.current_thread().name}

    @app.get("/weather/{city}")
    async def weather(city: str, upstream: UpstreamDep) -> Weather:
        try:
            return await upstream.current(city)
        except CityNotFound as err:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown city {city!r}") from err
        except UpstreamTimeout as err:
            raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, str(err)) from err
        except UpstreamUnavailable as err:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err

    @app.get("/weather")
    async def weather_many(
        upstream: UpstreamDep, city: Annotated[list[str], Query(min_length=1, max_length=10)]
    ) -> dict[str, Weather | str]:
        """``?city=Oslo&city=Lima``: all upstream calls run concurrently."""
        results = await asyncio.gather(*(upstream.current(c) for c in city), return_exceptions=True)
        return {
            c: (r if isinstance(r, Weather) else f"unavailable: {type(r).__name__}")
            for c, r in zip(city, results, strict=True)
        }

    @app.post("/signups", status_code=status.HTTP_202_ACCEPTED)
    async def signup(
        data: Signup, background: BackgroundTasks, outbox: Annotated[Outbox, Depends(get_outbox)]
    ) -> dict[str, str]:
        background.add_task(outbox.send_welcome, data.email, data.name)  # runs after the response
        return {"status": "accepted", "email": data.email}

    return app


# ======================================================================================
# A fake upstream for the demo (the tests use their own)
# ======================================================================================

FAKE_WEATHER = {
    "oslo": {"city": "Oslo", "temperature_c": -3.5, "condition": "snow"},
    "lima": {"city": "Lima", "temperature_c": 19.0, "condition": "cloudy"},
}


async def fake_weather_api(request: httpx.Request) -> httpx.Response:
    city = request.url.path.rsplit("/", 1)[1]
    if city == "slowtown":
        raise httpx.ReadTimeout("no answer", request=request)
    if city == "brokenville":
        return httpx.Response(200, json={"temp": "warm"})  # wrong shape
    if city in FAKE_WEATHER:
        return httpx.Response(200, json=FAKE_WEATHER[city])
    return httpx.Response(404)


def main() -> None:
    outbox = Outbox()
    app = create_app(httpx.MockTransport(fake_weather_api), outbox=outbox)
    with TestClient(app) as client:
        for url in ("/where/async", "/where/sync"):
            print(f"{url:14} -> {client.get(url).json()}")
        for city in ("oslo", "atlantis", "slowtown", "brokenville"):
            r = client.get(f"/weather/{city}")
            print(f"/weather/{city:12} -> {r.status_code} {r.json()}")
        print(
            "fan-out        ->",
            client.get("/weather", params={"city": ["oslo", "lima", "slowtown"]}).json(),
        )
        r = client.post("/signups", json={"name": "Ada", "email": "ada@example.com"})
        print("signup         ->", r.status_code, r.json())
    print("outbox after the response was sent:", outbox.sent)


def serve() -> None:
    import uvicorn

    uvicorn.run(create_app(httpx.MockTransport(fake_weather_api)), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    serve() if "--serve" in sys.argv else main()
