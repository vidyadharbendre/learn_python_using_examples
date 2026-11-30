"""Adapters: the outside world, plugged into the application's ports.

- ``memory``: in-memory storage (fast tests, demos).
- ``sqlite``: SQLite storage (persistence).
- ``notifications``: notifiers and clocks.
- ``cli``: a command-line interface (a *driving* adapter: it calls the use cases).

Adapters may import ``application`` and ``domain``. Inner layers never import adapters.
"""
