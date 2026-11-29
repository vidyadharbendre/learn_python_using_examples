"""
Lesson 5 — Settings with pydantic-settings: Typed Configuration from the Environment
===================================================================================

Module 04_pydantic_models · Lesson 5 of 6 · Previous: nested_and_serialization.py · Next: pydantic_in_practice.py

Every application needs configuration: a database URL, an API key, a debug flag. The
Twelve-Factor App rule is to keep it in **environment variables**, not in code. But
``os.environ`` gives you only strings, and a missing or misspelled variable is found at
3am when that code path finally runs. ``BaseSettings`` reads the environment (and ``.env``
files) **once, at startup**, converts and validates everything, and fails immediately with
a clear error if anything is missing.

This is the "config at the edge" idea from 03_testing/testable_code.py, done properly.

What you will learn
-------------------
- ``BaseSettings`` + ``SettingsConfigDict``: ``env_prefix`` (``LPE_DEBUG`` -> ``debug``),
  ``env_file``, ``env_nested_delimiter`` (``LPE_DATABASE__PORT`` -> ``database.port``).
- Priority order: **init arguments > environment variables > .env file > defaults**.
- Types from strings: ``"true"`` -> ``True``, ``"5433"`` -> ``5433``, ``'["a","b"]'`` -> list.
- ``SecretStr`` for credentials: hidden in ``repr``, logs, and tracebacks.
- Fail fast: a required setting with no value is a ``ValidationError`` at startup.
- Testing settings: ``monkeypatch.setenv`` and a ``tmp_path`` .env file, never your real one.
- Why ``.env`` is git-ignored but ``.env.example`` (no real secrets) is committed.

Key concepts
------------
twelve-factor config · environment variables · .env files · secrets · fail-fast startup

Prerequisites
-------------
- Python 3.11 or newer. Lessons 1–4. 03_testing/fixtures_and_setup.py (``monkeypatch``).
- **pydantic-settings** (a project dependency, a separate package from pydantic since v2).
  Check: ``python -c "import pydantic_settings; print(pydantic_settings.__version__)"``
  If missing: ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/04_pydantic_models/src/settings_and_config.py
    LPE_DEBUG=true LPE_DATABASE__PORT=6543 python src/lpe/modules/04_pydantic_models/src/settings_and_config.py

The demo writes its own temporary .env file, so it never reads (or prints) your real one.

How to test
-----------
::

    python -m pytest tests/modules/test_04_pydantic_models.py -k settings_and_config

Try it yourself
---------------
1. Copy ``.env.example`` (repo root) to ``.env``, fill in a fake key, and call
   ``load_settings(Path(".env"))`` in a Python shell. Then override one value with an
   environment variable and check which one wins.
2. Set ``LPE_LOG_LEVEL=LOUD``. What error do you get, and when?
3. Add a ``timeout_seconds: float = 5.0`` setting with ``Field(gt=0, le=60)``.

Further reading
---------------
- pydantic-settings docs:  https://docs.pydantic.dev/latest/concepts/pydantic_settings/
- The Twelve-Factor App, III. Config: https://12factor.net/config
- SecretStr:               https://docs.pydantic.dev/latest/api/types/#pydantic.types.SecretStr
- OWASP Secrets Management Cheat Sheet:
  https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
"""

import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseModel):
    host: str = "localhost"
    port: int = Field(default=5432, ge=1, le=65535)
    name: str = "app"
    user: str = "app"
    password: SecretStr = SecretStr("")

    def url(self, *, hide_password: bool = True) -> str:
        secret = "***" if hide_password else self.password.get_secret_value()
        return f"postgresql://{self.user}:{secret}@{self.host}:{self.port}/{self.name}"


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LPE_",  # only LPE_* variables are read: no clashes with other tools
        env_nested_delimiter="__",  # LPE_DATABASE__PORT -> database.port
        env_file=None,  # chosen explicitly by load_settings(), never implicitly
        env_file_encoding="utf-8",
        extra="ignore",  # unrelated LPE_* variables are ignored
    )

    app_name: str = "learn-python-examples"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_key: SecretStr  # required: startup fails without it
    allowed_hosts: list[str] = ["localhost"]  # from env as JSON: '["a.com","b.com"]'
    database: DatabaseSettings = DatabaseSettings()


def load_settings(env_file: Path | None = None) -> AppSettings:
    """The ONE place that reads configuration. Call it at startup, pass the result inward."""
    return AppSettings(_env_file=env_file)


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / ".env"
        env_file.write_text(
            "LPE_API_KEY=demo-not-a-real-key\n"
            "LPE_LOG_LEVEL=DEBUG\n"
            'LPE_ALLOWED_HOSTS=["example.com", "api.example.com"]\n'
            "LPE_DATABASE__HOST=db.internal\n",
            encoding="utf-8",
        )
        settings = load_settings(env_file)

    print("settings:     ", settings)  # api_key shows as '**********'
    print("debug:        ", settings.debug, type(settings.debug).__name__)
    print("allowed_hosts:", settings.allowed_hosts)
    print("database url: ", settings.database.url())
    print("api key length (the value itself is never printed):", len(settings.api_key))


if __name__ == "__main__":
    main()
