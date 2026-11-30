"""lpe.common — small, typed building blocks shared by the capstones.

Each module packages an idea taught in the course, so capstones can reuse it instead of
rewriting it:

==============  ==========================================================  ==========
Module          What it gives you                                           Taught in
==============  ==========================================================  ==========
``errors``      ``AppError`` hierarchy with codes, HTTP status, retryable   02, 08
``time``        ``Clock`` protocol, ``SystemClock``, ``FixedClock``          03, 07
``retry``       ``RetryPolicy`` with back-off + jitter, sync and async      05, 07
``config``      ``AppSettings`` (pydantic-settings) + ``load_settings``      04
``logging``     ``configure_logging`` (structlog, JSON or console)          11
``di``          a tiny dependency-injection ``Container``                   02, 12
``typing``      JSON type aliases                                           00
==============  ==========================================================  ==========

Everything here is deliberately small: read it, then use it.
"""
