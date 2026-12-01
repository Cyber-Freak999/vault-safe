# client/vaultsafe_client/commands/rotate.py
from __future__ import annotations

import argparse
import getpass
import sys
from typing import Any

from .. import cli
from ..client import RotationError


def register(subparsers: Any) -> None:
    p = subparsers.add_parser("rotate", help="rotate the master password")
    p.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    config = cli.load_config(args.config)
    client = cli.login(config)

    new_password = getpass.getpass("New master password: ")
    if new_password != getpass.getpass("Confirm new master password: "):
        print("error: passwords do not match", file=sys.stderr)
        return 1

    if not cli.require_strong_password(new_password, config.username):
        return 1

    try:
        client.rotate_master_password(new_password)
    except RotationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print("rotated")
    return 0
