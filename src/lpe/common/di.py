"""A tiny dependency-injection container for composition roots (module 12).

Most code should simply receive its dependencies as arguments. A container helps only at
the edge, where an application is wired together: register factories once, resolve the
top-level objects, and ``override`` any of them in tests.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypeVar, cast

from .errors import ConfigurationError

T = TypeVar("T")


@dataclass
class _Registration:
    factory: Callable[[Container], Any]
    singleton: bool


class Container:
    def __init__(self) -> None:
        self._registrations: dict[type[Any], _Registration] = {}
        self._instances: dict[type[Any], Any] = {}
        self._resolving: list[type[Any]] = []

    def register(
        self, key: type[T], factory: Callable[[Container], T], *, singleton: bool = True
    ) -> None:
        self._registrations[key] = _Registration(factory, singleton)
        self._instances.pop(key, None)

    def register_instance(self, key: type[T], instance: T) -> None:
        self.register(key, lambda _c: instance)

    def resolve(self, key: type[T]) -> T:
        if key in self._instances:
            return cast(T, self._instances[key])
        registration = self._registrations.get(key)
        if registration is None:
            raise ConfigurationError(f"nothing registered for {key.__name__}")
        if key in self._resolving:
            chain = " -> ".join(k.__name__ for k in (*self._resolving, key))
            raise ConfigurationError(f"circular dependency: {chain}")
        self._resolving.append(key)
        try:
            instance = registration.factory(self)
        finally:
            self._resolving.pop()
        if registration.singleton:
            self._instances[key] = instance
        return cast(T, instance)

    @contextmanager
    def override(self, key: type[T], instance: T) -> Generator[T, None, None]:
        """Temporarily replace a dependency (tests), restoring everything afterwards."""
        saved_registration = self._registrations.get(key)
        saved_instance = self._instances.pop(key, None)
        self.register_instance(key, instance)
        try:
            yield instance
        finally:
            self._instances.pop(key, None)
            if saved_registration is None:
                self._registrations.pop(key, None)
            else:
                self._registrations[key] = saved_registration
            if saved_instance is not None:
                self._instances[key] = saved_instance
