"""
Lesson 2 — Strings
==================

Module 00_basics · Lesson 2 of 8 · Previous: variables_and_types.py · Next: data_structures.py

What you will learn
-------------------
- Strings are *immutable*: every method returns a new string.
- Everyday methods: ``split``, ``join``, ``lower``, ``upper``, ``isalnum``, ``strip``.
- Slicing with ``s[start:stop:step]``, including ``s[::-1]`` to reverse.
- f-strings and the format mini-language (``f"{amount:,.2f}"``).
- Validating input and raising ``ValueError`` for bad arguments.

Key concepts
------------
immutability · slicing · f-strings · format specifiers · generator expressions in ``join``

Prerequisites
-------------
- Python 3.11 or newer.
- Nothing to install: standard library only.
- Dev tools for tests (once, from repo root): ``pip install -e ".[dev]"``

How to run
----------
::

    python src/lpe/modules/00_basics/src/strings.py

How to test
-----------
::

    python -m pytest tests/modules/test_00_basics.py -k strings

Try it yourself
---------------
1. Write ``count_vowels(text: str) -> int``.
2. Change ``format_price`` to put the currency symbol first: ``"$1,234.57"``.
3. Make ``truncate`` avoid cutting a word in half.

Further reading
---------------
- String methods:      https://docs.python.org/3/library/stdtypes.html#string-methods
- Format mini-language: https://docs.python.org/3/library/string.html#format-specification-mini-language
- f-strings tutorial:  https://docs.python.org/3/tutorial/inputoutput.html#formatted-string-literals
"""

from __future__ import annotations


def normalize_whitespace(text: str) -> str:
    """Collapse runs of whitespace into single spaces and trim the ends.

    ``str.split()`` with no argument splits on any whitespace and drops empties.
    """
    return " ".join(text.split())


def is_palindrome(text: str) -> bool:
    """Ignore case and non-alphanumeric characters. ``[::-1]`` reverses a sequence."""
    cleaned = "".join(ch.lower() for ch in text if ch.isalnum())
    return cleaned == cleaned[::-1]


def initials(full_name: str) -> str:
    """'ada lovelace' -> 'A.L.'"""
    return "".join(f"{part[0].upper()}." for part in full_name.split())


def format_price(amount: float, currency: str = "USD") -> str:
    """f-string format spec: ``,`` adds thousands separators, ``.2f`` gives 2 decimals."""
    return f"{amount:,.2f} {currency}"


def truncate(text: str, max_length: int, suffix: str = "...") -> str:
    """Shorten text to at most ``max_length`` characters, including the suffix."""
    if max_length < len(suffix):
        raise ValueError("max_length must be at least the suffix length")
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def main() -> None:
    print(repr(normalize_whitespace("  hello    world \n ")))
    print("Racecar palindrome?", is_palindrome("Racecar"))
    print("'A man, a plan…' palindrome?", is_palindrome("A man, a plan, a canal: Panama"))
    print("Initials:", initials("ada king lovelace"))
    print("Price:", format_price(1234567.891))
    print("Truncate:", truncate("Python is a great first language", 15))

    s = "immutable"
    upper = s.upper()  # methods return NEW strings; s itself never changes
    print(s, "->", upper)


if __name__ == "__main__":
    main()
