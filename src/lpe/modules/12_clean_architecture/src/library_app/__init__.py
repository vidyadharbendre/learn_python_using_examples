"""library_app — a small library-lending application, structured in clean-architecture layers.

This package is the codebase that the 12_clean_architecture lessons walk through.

Layers, from the inside out. Each one may import only the layers listed *below* it:

    bootstrap.py          composition root: builds the app from config (imports everything)
    adapters/             the outside world: SQLite, in-memory storage, notifiers, clocks, CLI
    application.py        use cases + the ports (Protocols) they need
    domain.py             entities, value objects, rules, events (imports only the stdlib)

The dependency rule: source code dependencies point INWARDS. The domain knows nothing
about the application; the application knows nothing about SQLite or the command line.
Lesson 5 (``enforcing_boundaries.py``) checks this rule automatically.
"""
