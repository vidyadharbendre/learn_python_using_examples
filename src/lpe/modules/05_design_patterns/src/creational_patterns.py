"""
Lesson 1 — Creational Patterns: Factory, Builder, and Singleton (and Its Alternatives)
======================================================================================

Module 05_design_patterns · Lesson 1 of 6 · Previous module: 04_pydantic_models · Next: strategy_and_command.py

Creational patterns answer one question: **who creates an object, and how?** When the
caller has to know the exact class, every constructor argument, and the right order of
setup steps, creation logic leaks everywhere. These patterns put it in one place.

Python changes the picture a lot: classes are callables, functions are objects, modules
are already singletons, and keyword arguments with defaults remove most of the need for
a builder. So this lesson shows each classic pattern **and** its idiomatic Python form.

What you will learn
-------------------
- **Factory**: ``parser_for("data.csv")`` returns the right object; the caller never names
  a concrete class. A registry plus a class decorator lets new formats plug in.
- **Factory method as a classmethod**: alternative constructors like ``HttpRequest.get(url)``
  (the same idea as ``dict.fromkeys`` or ``datetime.fromisoformat``).
- **Builder**: a fluent ``RequestBuilder`` that collects settings step by step and validates
  them once, in ``build()``, producing an immutable object.
- **Singleton**: why the classic ``__new__`` version is hidden global state, and the
  Pythonic alternatives: a module-level object or a ``@functools.cache`` getter.

Key concepts
------------
factory · registry · class decorator · alternative constructor · builder · fluent interface ·
immutability · singleton · global state

Prerequisites
-------------
- Python 3.11 or newer (``typing.Self``).
- 01_oop_foundations (classmethods, dataclasses) and 02_solid/open_closed.py (registries).
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/05_design_patterns/src/creational_patterns.py

How to test
-----------
::

    python -m pytest tests/modules/test_05_design_patterns.py -k creational

Try it yourself
---------------
1. Register a ``TsvParser`` for ``.tsv`` files. Which existing lines did you have to edit?
2. Add ``.bearer_token(token)`` to ``RequestBuilder``; make ``build()`` reject a request
   that has both a bearer token and an explicit ``Authorization`` header.
3. Write a test that changes ``LPE_ENV`` and calls ``get_config()``. Why does it fail until
   you call ``get_config.cache_clear()``? What does that tell you about singletons?
4. Rewrite ``RequestBuilder`` usage as a plain ``HttpRequest(...)`` call with keyword
   arguments. When is the builder still worth having?

Further reading
---------------
- Factory method:     https://refactoring.guru/design-patterns/factory-method
- Builder:            https://refactoring.guru/design-patterns/builder
- Singleton:          https://refactoring.guru/design-patterns/singleton
- Python-specific patterns (Brandon Rhodes): https://python-patterns.guide/
- The Global Object pattern: https://python-patterns.guide/python/module-globals/
- functools.cache:    https://docs.python.org/3/library/functools.html#functools.cache
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import PurePath
from types import MappingProxyType
from typing import ClassVar, Protocol, Self, TypeVar

Row = dict[str, str]

# ======================================================================================
# FACTORY: the caller asks for "a parser for this file", not for a specific class
# ======================================================================================


class Parser(Protocol):
    def parse(self, text: str) -> list[Row]: ...


ParserT = TypeVar("ParserT", bound=Parser)

# extension -> class. Classes are callables that return instances, so a class IS a factory.
_PARSERS: dict[str, Callable[[], Parser]] = {}


def register_parser(*extensions: str) -> Callable[[type[ParserT]], type[ParserT]]:
    """Class decorator: ``@register_parser(".csv")`` adds the class to the registry."""

    def decorator(cls: type[ParserT]) -> type[ParserT]:
        for ext in extensions:
            if ext in _PARSERS:
                raise ValueError(f"a parser for {ext!r} is already registered")
            _PARSERS[ext] = cls
        return cls  # return the class unchanged, so it still works as a normal class

    return decorator


@register_parser(".csv")
class CsvParser:
    def parse(self, text: str) -> list[Row]:
        return list(csv.DictReader(io.StringIO(text)))


@register_parser(".json")
class JsonParser:
    def parse(self, text: str) -> list[Row]:
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("expected a JSON array of objects")
        return [{str(k): str(v) for k, v in item.items()} for item in data]


@register_parser(".kv", ".properties")
class KeyValueParser:
    """One record per line: ``name=Ada; role=admin``."""

    def parse(self, text: str) -> list[Row]:
        rows: list[Row] = []
        for line in text.splitlines():
            if not line.strip():
                continue
            pairs = (part.split("=", 1) for part in line.split(";"))
            rows.append({key.strip(): value.strip() for key, value in pairs})
        return rows


def parser_for(filename: str) -> Parser:
    """The factory: choose and create the parser from the file name alone."""
    suffix = PurePath(filename).suffix.lower()
    try:
        factory = _PARSERS[suffix]
    except KeyError:
        known = ", ".join(sorted(_PARSERS))
        raise ValueError(f"no parser for {suffix or filename!r} (known: {known})") from None
    return factory()


def supported_extensions() -> list[str]:
    return sorted(_PARSERS)


# ======================================================================================
# FACTORY METHOD + BUILDER: building a valid, immutable HTTP request
# ======================================================================================

METHODS_WITH_BODY = frozenset({"POST", "PUT", "PATCH"})


@dataclass(frozen=True)
class HttpRequest:
    """The product. Frozen: once built it cannot drift into an invalid state."""

    method: str
    url: str
    # MappingProxyType is a read-only view of a dict, so even the headers can't be changed.
    headers: MappingProxyType[str, str] = field(default_factory=lambda: MappingProxyType({}))
    query: tuple[tuple[str, str], ...] = ()
    body: str | None = None
    timeout: float = 10.0

    # Factory methods: named alternative constructors for the common cases.
    @classmethod
    def get(cls, url: str) -> Self:
        return cls(method="GET", url=url)

    @classmethod
    def post_json(cls, url: str, payload: object) -> Self:
        return cls(
            method="POST",
            url=url,
            headers=MappingProxyType({"Content-Type": "application/json"}),
            body=json.dumps(payload),
        )

    def full_url(self) -> str:
        if not self.query:
            return self.url
        return self.url + "?" + "&".join(f"{k}={v}" for k, v in self.query)


class RequestBuilder:
    """Collects settings step by step (each method returns ``self``), validates in build()."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._method = "GET"
        self._headers: dict[str, str] = {}
        self._query: list[tuple[str, str]] = []
        self._body: str | None = None
        self._timeout = 10.0

    def method(self, method: str) -> Self:
        self._method = method.upper()
        return self

    def header(self, name: str, value: str) -> Self:
        self._headers[name] = value
        return self

    def query(self, name: str, value: object) -> Self:
        self._query.append((name, str(value)))
        return self

    def json_body(self, payload: object) -> Self:
        self._body = json.dumps(payload)
        return self.header("Content-Type", "application/json")

    def timeout(self, seconds: float) -> Self:
        self._timeout = seconds
        return self

    def build(self) -> HttpRequest:
        """All the cross-setting rules live here, in one place."""
        if not self._url.startswith(("http://", "https://")):
            raise ValueError(f"url must start with http:// or https://, got {self._url!r}")
        if self._body is not None and self._method not in METHODS_WITH_BODY:
            raise ValueError(f"{self._method} requests cannot have a body")
        if self._timeout <= 0:
            raise ValueError("timeout must be positive")
        return HttpRequest(
            method=self._method,
            url=self._url,
            headers=MappingProxyType(
                dict(self._headers)
            ),  # copy: later builder calls can't leak in
            query=tuple(self._query),
            body=self._body,
            timeout=self._timeout,
        )


# ======================================================================================
# SINGLETON — BEFORE: the classic version (hidden, mutable, shared global state)
# ======================================================================================


class LegacyConfigSingleton:
    """Every ``LegacyConfigSingleton()`` call returns the SAME object.

    Problems: it *looks* like creating a new object but isn't; any code anywhere can change
    it; tests leak state into each other; and you can't have two configs (e.g. in a test).
    """

    _instance: ClassVar[LegacyConfigSingleton | None] = None
    values: dict[str, str]

    def __new__(cls) -> LegacyConfigSingleton:
        if cls._instance is None:
            instance = super().__new__(cls)
            instance.values = {}
            cls._instance = instance
        return cls._instance


# ======================================================================================
# SINGLETON — AFTER: an immutable object, created once by a cached getter
# ======================================================================================


@dataclass(frozen=True)
class AppConfig:
    environment: str = "dev"
    feature_flags: frozenset[str] = frozenset()

    @property
    def is_production(self) -> bool:
        return self.environment == "prod"


@cache  # runs once; later calls return the same object. Tests can call get_config.cache_clear().
def get_config() -> AppConfig:
    flags = os.environ.get("LPE_FEATURE_FLAGS", "")
    return AppConfig(
        environment=os.environ.get("LPE_ENV", "dev"),
        feature_flags=frozenset(f.strip() for f in flags.split(",") if f.strip()),
    )


# Even simpler: a module is imported once, so a module-level object is already shared.
# Prefer passing the config in as an argument (02_solid, DIP) over reaching for it globally.
DEFAULT_CONFIG = AppConfig()


def main() -> None:
    print("— Factory —")
    print("supported:", supported_extensions())
    for filename, text in [
        ("people.csv", "name,role\nAda,admin\nLin,viewer\n"),
        ("people.json", '[{"name": "Grace", "role": "editor"}]'),
        ("people.kv", "name=Alan; role=viewer\n"),
    ]:
        parser = parser_for(filename)
        print(f"{filename:12} -> {type(parser).__name__:15} {parser.parse(text)}")
    try:
        parser_for("people.xlsx")
    except ValueError as err:
        print("error:", err)

    print("\n— Factory method + Builder —")
    print(HttpRequest.get("https://api.example.com/users"))
    request = (
        RequestBuilder("https://api.example.com/orders")
        .method("post")
        .header("X-Request-Id", "abc-123")
        .query("dry_run", True)
        .json_body({"sku": "ABC-0001", "quantity": 2})
        .timeout(5)
        .build()
    )
    print(request.method, request.full_url(), dict(request.headers), request.body)
    try:
        RequestBuilder("https://api.example.com").json_body({"x": 1}).build()
    except ValueError as err:
        print("error:", err)

    print("\n— Singleton —")
    a, b = LegacyConfigSingleton(), LegacyConfigSingleton()
    a.values["debug"] = "true"
    print("classic: a is b ->", a is b, "| b.values changed too:", b.values)
    print("cached getter: same object ->", get_config() is get_config(), get_config())


if __name__ == "__main__":
    main()
