"""A command-line interface: a *driving* adapter.

It turns command-line arguments into use-case calls, and results or errors into text and
exit codes. It contains no business rules: ask "could I add an HTTP API next to this
without copying any logic?". The answer must be yes.
"""

from __future__ import annotations

import argparse
from typing import TextIO

from ..application import ApplicationError, Library
from ..domain import DomainError, InvalidIsbn


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="library", description="Library lending, from the command line."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add_book = commands.add_parser("add-book", help="add a title to the catalogue")
    add_book.add_argument("isbn")
    add_book.add_argument("title")
    add_book.add_argument("--copies", type=int, default=1)
    register = commands.add_parser("register", help="register a member")
    register.add_argument("member_id")
    register.add_argument("name")
    for name in ("borrow", "return", "renew"):
        sub = commands.add_parser(name, help=f"{name} a book")
        sub.add_argument("member_id")
        sub.add_argument("isbn")
    status = commands.add_parser("status", help="show a member's loans")
    status.add_argument("member_id")
    return parser


def run(argv: list[str], library: Library, out: TextIO) -> int:
    """Exit codes: 0 ok, 1 refused by a business rule, 2 bad input or not found.

    (``argparse`` itself exits with 2 for unknown commands or missing arguments.)
    """
    args = build_parser().parse_args(argv)
    try:
        if args.command == "add-book":
            library.add_book(args.isbn, args.title, args.copies)
            print(
                f"added {args.title!r} ({args.copies} {'copy' if args.copies == 1 else 'copies'})",
                file=out,
            )
        elif args.command == "register":
            library.register_member(args.member_id, args.name)
            print(f"registered {args.name}", file=out)
        elif args.command in ("borrow", "renew"):
            action = library.borrow if args.command == "borrow" else library.renew
            receipt = action(args.member_id, args.isbn)
            print(
                f"{args.command} ok: {receipt.title!r} due {receipt.due_on} (loan {receipt.loan_id})",
                file=out,
            )
        elif args.command == "return":
            returned = library.return_book(args.member_id, args.isbn)
            fee = f", late fee {returned.fee}" if returned.days_late else ""
            print(f"returned {returned.title!r}{fee}", file=out)
        elif args.command == "status":
            summary = library.summary(args.member_id)
            print(
                f"{summary.name}: {len(summary.loans)} loan(s), can borrow {summary.can_borrow} more",
                file=out,
            )
            for loan in summary.loans:
                flag = "  OVERDUE" if loan.overdue else ""
                print(
                    f"  {loan.title!r} due {loan.due_on} (renewed {loan.renewals}x){flag}", file=out
                )
    except InvalidIsbn as err:  # malformed input: the user typed something wrong
        print(f"error: {err}", file=out)
        return 2
    except DomainError as err:  # a rule said no: the request was understood but refused
        print(f"refused: {err}", file=out)
        return 1
    except ApplicationError as err:  # unknown member/book, duplicates
        print(f"error: {err}", file=out)
        return 2
    return 0
