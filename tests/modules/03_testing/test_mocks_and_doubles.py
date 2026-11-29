"""Lesson 4 tests — test doubles.

Code under test: src/lpe/modules/03_testing/src/mocks_and_doubles.py

What this file demonstrates, top to bottom:
1. Hand-written doubles: dummy, stub, fake, spy. (Often all you need.)
2. ``unittest.mock``: Mock(spec=...), return_value, side_effect, call assertions.
3. ``create_autospec``: a mock that copies a real class's method signatures.
4. Patching a third-party call where it is USED (monkeypatch and mock.patch.object).

Run:  python -m pytest tests/modules/03_testing/test_mocks_and_doubles.py -v
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

import httpx
import pytest

LESSON = Path(__file__).resolve().parents[3] / "src/lpe/modules/03_testing/src/mocks_and_doubles.py"


def load(path: Path) -> ModuleType:
    name = f"testing_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # required by @dataclass
    spec.loader.exec_module(module)
    return module


md = load(LESSON)
DUMMY: Any = object()  # a DUMMY: fills a parameter slot, must never be used


# --- 1. Hand-written doubles -----------------------------------------------------------


class StubApi:
    """STUB: returns canned data so we can steer the code down a path."""

    def __init__(self, temp: float = 20.0, summary: str = "cloudy") -> None:
        self.reply = {"temp": temp, "summary": summary}
        self.calls = 0

    def fetch(self, city: str) -> dict[str, Any]:
        self.calls += 1
        return dict(self.reply)


class FailingApi:
    """STUB for the unhappy path."""

    def fetch(self, city: str) -> dict[str, Any]:
        raise md.WeatherApiError("service unavailable")


class SpyAlerts:
    """SPY: works, and remembers what happened so the test can check afterwards."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, message: str) -> None:
        self.messages.append(message)


def test_forecast_parses_api_reply() -> None:
    service = md.WeatherService(StubApi(21.5, "sunny"), md.DictCache(), DUMMY)
    assert service.forecast("Paris") == md.Forecast("Paris", 21.5, "sunny")


def test_second_lookup_comes_from_cache() -> None:
    api = StubApi()
    service = md.WeatherService(api, md.DictCache(), DUMMY)  # DictCache is a FAKE
    service.forecast("Paris")
    service.forecast("paris")  # the fake cache is case-insensitive, like the real one
    assert api.calls == 1


def test_api_failure_returns_none() -> None:
    service = md.WeatherService(FailingApi(), md.DictCache(), DUMMY)
    assert service.forecast_or_none("Paris") is None


def test_heat_alert_is_sent_when_hot() -> None:
    alerts = SpyAlerts()
    service = md.WeatherService(StubApi(temp=38.0), md.DictCache(), alerts)
    assert service.check_heat("Seville") is True
    assert alerts.messages == ["Heat alert for Seville: 38.0°C"]


def test_no_alert_below_the_limit() -> None:
    alerts = SpyAlerts()
    service = md.WeatherService(StubApi(temp=34.9), md.DictCache(), alerts)
    assert service.check_heat("Seville") is False
    assert alerts.messages == []


# --- 2. unittest.mock ------------------------------------------------------------------


def test_mock_return_value_and_call_assertions() -> None:
    api = mock.Mock(spec=md.HttpWeatherApi)  # spec: only real attribute names allowed
    api.fetch.return_value = {"temp": 10, "summary": "rain"}
    alerts = mock.Mock(spec=["send"])

    service = md.WeatherService(api, md.DictCache(), alerts)
    service.check_heat("Bergen")

    api.fetch.assert_called_once_with("Bergen")  # behaviour verification
    alerts.send.assert_not_called()


def test_spec_catches_typos() -> None:
    api = mock.Mock(spec=md.HttpWeatherApi)
    with pytest.raises(AttributeError):
        api.fecth("x")  # a bare Mock() would happily accept this typo


def test_side_effect_raises() -> None:
    api = mock.Mock(spec=md.HttpWeatherApi)
    api.fetch.side_effect = md.WeatherApiError("timeout")
    service = md.WeatherService(api, md.DictCache(), DUMMY)
    assert service.forecast_or_none("Paris") is None


def test_side_effect_sequence_simulates_recovery() -> None:
    api = mock.Mock(spec=md.HttpWeatherApi)
    api.fetch.side_effect = [md.WeatherApiError("blip"), {"temp": 5, "summary": "snow"}]
    service = md.WeatherService(api, md.DictCache(), DUMMY)

    assert service.forecast_or_none("Oslo") is None  # first call fails
    assert service.forecast_or_none("Oslo") == md.Forecast("Oslo", 5.0, "snow")  # then works
    assert api.fetch.call_count == 2
    assert api.fetch.call_args_list == [mock.call("Oslo"), mock.call("Oslo")]


# --- 3. create_autospec ----------------------------------------------------------------


def test_autospec_checks_call_signatures() -> None:
    api = mock.create_autospec(md.HttpWeatherApi, instance=True)
    api.fetch.return_value = {"temp": 30, "summary": "humid"}
    assert md.WeatherService(api, md.DictCache(), DUMMY).forecast("Lima").temp_c == 30.0

    with pytest.raises(TypeError):
        api.fetch("Lima", "unexpected extra argument")  # wrong signature is caught


# --- 4. Patching httpx where HttpWeatherApi uses it ------------------------------------


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("GET", "https://weather.example.com")
            raise httpx.HTTPStatusError(
                "boom", request=request, response=httpx.Response(self.status_code)
            )

    def json(self) -> dict[str, Any]:
        return self._payload


def test_http_api_with_monkeypatch(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_get(url: str, **kwargs: Any) -> FakeResponse:
        seen.update(url=url, **kwargs)
        return FakeResponse({"temp": 12.5, "summary": "windy"})

    # Patch the name the lesson module looks up: md.httpx.get (no real network call)
    monkeypatch.setattr(md.httpx, "get", fake_get)

    assert md.HttpWeatherApi("https://api.test").fetch("Cork") == {"temp": 12.5, "summary": "windy"}
    assert seen["url"] == "https://api.test/v1/current"
    assert seen["params"] == {"city": "Cork"}


def test_http_errors_become_weather_api_errors() -> None:
    with (
        mock.patch.object(md.httpx, "get", return_value=FakeResponse({}, status=503)) as fake_get,
        pytest.raises(md.WeatherApiError, match="lookup failed for Cork"),
    ):
        md.HttpWeatherApi().fetch("Cork")
    fake_get.assert_called_once()


def test_mocks_and_doubles_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    md.main()
    assert "ALERT: Heat alert for Seville" in capsys.readouterr().out
