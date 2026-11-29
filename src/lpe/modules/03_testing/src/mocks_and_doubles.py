"""
Lesson 4 — Test Doubles: Dummies, Stubs, Fakes, Spies, and Mocks
================================================================

Module 03_testing · Lesson 4 of 6 · Previous: parametrize_and_markers.py · Next: testable_code.py

    code:  src/lpe/modules/03_testing/src/mocks_and_doubles.py     (this file)
    tests: tests/modules/03_testing/test_mocks_and_doubles.py      (the lesson)

``WeatherService`` depends on three things you don't want in a unit test: a network API,
a cache, and an alert channel. Because they are **injected** (02_solid lesson 5), a test
can hand it stand-ins called **test doubles**. Each kind has a job:

=========  ===============================================  ==========================
Double     What it does                                     In the tests
=========  ===============================================  ==========================
Dummy      Passed in but never used; just fills a slot      ``object()`` as alerts
Stub       Returns canned answers to drive a code path      ``StubApi`` returns JSON
Fake       A real, lightweight working implementation       ``DictCache`` (this file)
Spy        Records how it was called, for later asserts     ``SpyAlerts.messages``
Mock       Pre-programmed object that verifies calls        ``unittest.mock.Mock``
=========  ===============================================  ==========================

What you will learn
-------------------
- The five kinds of test double, and choosing the simplest one that works.
- ``unittest.mock``: ``Mock(spec=...)``, ``create_autospec``, ``return_value``,
  ``side_effect`` (raise errors or return a sequence), ``assert_called_once_with``.
- Patching where a name is **used**: ``monkeypatch.setattr(module.httpx, "get", ...)`` and
  ``unittest.mock.patch.object``.
- Why ``spec``/``autospec`` matter: a bare ``Mock()`` accepts ANY method name, typos included.
- State verification (check the result) vs behaviour verification (check the calls), and
  why to prefer state when you can.

Key concepts
------------
test doubles · unittest.mock · patching · spec/autospec · state vs behaviour verification

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–3 and 02_solid/dependency_inversion.py.
- ``unittest.mock`` is in the standard library. ``httpx`` is a project dependency
  (installed by ``pip install -e ".[dev]"``); the tests never touch the network.

How to run
----------
::

    python src/lpe/modules/03_testing/src/mocks_and_doubles.py

How to test
-----------
::

    python -m pytest tests/modules/03_testing/test_mocks_and_doubles.py -v

Try it yourself
---------------
1. In a test, replace ``Mock(spec=...)`` with a bare ``Mock()`` and call a misspelled
   method (``api.fecth("x")``). Does the test notice? Now put ``spec`` back.
2. Write a test that the service *does not* call the API on a cache hit, first with a
   spy, then with a mock (``assert_not_called``). Which is easier to read?
3. Add a ``max_age`` to ``DictCache`` and test expiry. (Hint: lesson 5 shows how to inject
   a clock so you don't need ``time.sleep``.)

Further reading
---------------
- unittest.mock docs:       https://docs.python.org/3/library/unittest.mock.html
- Where to patch:           https://docs.python.org/3/library/unittest.mock.html#where-to-patch
- Martin Fowler, "Mocks Aren't Stubs":  https://martinfowler.com/articles/mocksArentStubs.html
- Test doubles (Gerard Meszaros):       http://xunitpatterns.com/Test%20Double.html
- Next step for HTTP: ``respx`` (already in dev extras) mocks httpx; module 07 uses it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class Forecast:
    city: str
    temp_c: float
    condition: str


class WeatherApiError(Exception):
    pass


# --- The dependencies, as small Protocols -----------------------------------------------


class WeatherApi(Protocol):
    def fetch(self, city: str) -> dict[str, Any]:
        """Return raw JSON like {"temp": 21.5, "summary": "sunny"} or raise WeatherApiError."""
        ...


class ForecastCache(Protocol):
    def get(self, city: str) -> Forecast | None: ...

    def set(self, city: str, forecast: Forecast) -> None: ...


class AlertSender(Protocol):
    def send(self, message: str) -> None: ...


# --- Real implementations ---------------------------------------------------------------


class HttpWeatherApi:
    """The real thing: talks to a web API with httpx. Never called by unit tests."""

    def __init__(self, base_url: str = "https://weather.example.com") -> None:
        self.base_url = base_url

    def fetch(self, city: str) -> dict[str, Any]:
        try:
            response = httpx.get(f"{self.base_url}/v1/current", params={"city": city}, timeout=5)
            response.raise_for_status()
        except httpx.HTTPError as err:
            raise WeatherApiError(f"weather lookup failed for {city}: {err}") from err
        data: dict[str, Any] = response.json()
        return data


class DictCache:
    """A FAKE: a genuinely working cache, just in memory instead of Redis."""

    def __init__(self) -> None:
        self._data: dict[str, Forecast] = {}

    def get(self, city: str) -> Forecast | None:
        return self._data.get(city.lower())

    def set(self, city: str, forecast: Forecast) -> None:
        self._data[city.lower()] = forecast


# --- The code under test -----------------------------------------------------------------


class WeatherService:
    def __init__(self, api: WeatherApi, cache: ForecastCache, alerts: AlertSender) -> None:
        self.api = api
        self.cache = cache
        self.alerts = alerts

    def forecast(self, city: str) -> Forecast:
        cached = self.cache.get(city)
        if cached is not None:
            return cached
        raw = self.api.fetch(city)
        forecast = Forecast(city=city, temp_c=float(raw["temp"]), condition=str(raw["summary"]))
        self.cache.set(city, forecast)
        return forecast

    def forecast_or_none(self, city: str) -> Forecast | None:
        try:
            return self.forecast(city)
        except WeatherApiError:
            return None

    def check_heat(self, city: str, limit_c: float = 35.0) -> bool:
        """Send an alert and return True when the temperature reaches ``limit_c``."""
        forecast = self.forecast(city)
        if forecast.temp_c >= limit_c:
            self.alerts.send(f"Heat alert for {city}: {forecast.temp_c:.1f}°C")
            return True
        return False


class _PrintAlerts:
    def send(self, message: str) -> None:
        print("ALERT:", message)


class _CannedApi:
    """Demo only, so main() runs offline."""

    def fetch(self, city: str) -> dict[str, Any]:
        return {"temp": 37.2 if city == "Seville" else 18.0, "summary": "sunny"}


def main() -> None:
    service = WeatherService(_CannedApi(), DictCache(), _PrintAlerts())
    for city in ("Oslo", "Seville"):
        print(city, "->", service.forecast(city), "| heat alert sent:", service.check_heat(city))


if __name__ == "__main__":
    main()
