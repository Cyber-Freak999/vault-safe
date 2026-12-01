# client/vaultsafe_client/commands/rotate.py
from __future__ import annotations

import argparse
import getpass
import sys
from typing import Any

from .. import cli
from ..kdf import DefaultParams, derive_kek, derive_verifier, generate_salt
from ..strength import check_strength


def register(subparsers: Any) -> None:
    p = subparsers.add_parser("rotate", help="rotate the master password")
    p.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    config = cli.load_config(args.config)
    client = cli.login(config)
    old_kek = client.current_kek()

    new_password = getpass.getpass("New master password: ")
    if new_password != getpass.getpass("Confirm new master password: "):
        print("error: passwords do not match", file=sys.stderr)
        return 1

    strength = check_strength(new_password, config.username)
    if not strength.ok:
        for issue in strength.issues:
            print(f"error: {issue}", file=sys.stderr)
        return 1

    kdf_salt = generate_salt()
    new_kek = derive_kek(new_password, kdf_salt, DefaultParams)
    verifier_salt = generate_salt()
    verifier = derive_verifier(new_kek, verifier_salt, DefaultParams)

    plaintext: dict[int, dict[str, str]] = {}
    for vault in client.list_vaults():
        for item in client.list_items(int(vault["id"])):
            item_id = int(item["id"])
            plaintext[item_id] = client.get_secret(item_id)

    client._kek = new_kek
    try:
        for item_id, secrets in plaintext.items():
            client.update_item(item_id, secret_fields=secrets)
        client.change_password(
            kdf_salt=kdf_salt,
            verifier_salt=verifier_salt,
            verifier=verifier,
            kdf_params=DefaultParams,
        )
    except Exception:
        client._kek = old_kek
        rollback_failed = False
        for item_id, secrets in plaintext.items():
            try:
                client.update_item(item_id, secret_fields=secrets)
            except Exception:
                rollback_failed = True
        if rollback_failed:
            print(
                "error: rollback failed after rotation error; some items may require re-rotation",
                file=sys.stderr,
            )
        else:
            print(
                "error: rotation failed; restored old password; no changes made",
                file=sys.stderr,
            )
        return 1

    print("rotated")
    return 0
