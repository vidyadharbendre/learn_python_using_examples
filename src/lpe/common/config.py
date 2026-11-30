"""Typed configuration from environment variables (and optionally a ``.env`` file).

Subclass ``AppSettings`` for a capstone's own settings; keep the ``LPE_`` prefix so all
of them are configured the same way. ``load_settings`` turns pydantic's validation
error into one readable ``ConfigurationError`` at startup (fail fast, module 04).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigurationError

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LPE_",
        env_nested_delimiter="__",
        env_file=None,  # opt in per call, so tests never read a developer's real .env
        extra="ignore",
    )

    app_name: str = "lpe"
    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: LogLevel = "INFO"
    log_json: bool = False


S = TypeVar("S", bound=AppSettings)


def load_settings(cls: type[S], *, env_file: Path | None = None, **overrides: Any) -> S:
    """Priority: ``overrides`` > environment variables > ``env_file`` > defaults."""
    try:
        return cls(_env_file=env_file, **overrides)  # _env_file: a pydantic-settings init option
    except ValidationError as err:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '<settings>'}: {e['msg']}" for e in err.errors()
        )
        raise ConfigurationError(
            f"invalid {cls.__name__}: {problems}", details={"errors": err.error_count()}
        ) from err
