"""Coranto CLI 子命令。"""

import argparse
from uuid import UUID


def resource_id(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise argparse.ArgumentTypeError("Expected a resource UUID.") from None


def fields(args, *names: str) -> dict:
    return {name: vars(args)[name] for name in names if vars(args).get(name) is not None}


def page_options(parser, *, flexible: bool = False) -> None:
    parser.add_argument("--page", type=int)
    parser.add_argument("--page-size", type=int, choices=None if flexible else (20, 50, 100))
