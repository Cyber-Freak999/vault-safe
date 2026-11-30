# client/vaultsafe_client/commands/rotate.py
from __future__ import annotations

import argparse
import base64
import getpass
import sys
from typing import Any

from .. import cli
from ..kdf import DefaultParams, derive_kek, derive_verifier, generate_salt
from ..strength import check_strength


def register(subparsers: Any) -> None:
    p = subparsers.add_parser("rotate", help="rotate the master password")
    p.add_argument("--vault", type=int, default=None, help="vault id override")
    p.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    config = cli.load_config(args.config)
    client = cli.login(config)
    vault_id = cli.resolve_vault(config, client, args.config, explicit=args.vault)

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
    for item in client.list_items(vault_id):
        item_id = int(item["id"])
        plaintext[item_id] = client.get_secret(item_id)

    client._kek = new_kek
    for item_id, secrets in plaintext.items():
        client.update_item(item_id, secret_fields=secrets)

    client._request(
        "POST",
        "/api/auth/change-password",
        json={
            "kdf_salt": base64.b64encode(kdf_salt).decode("ascii"),
            "verifier_salt": base64.b64encode(verifier_salt).decode("ascii"),
            "verifier": base64.b64encode(verifier).decode("ascii"),
            "kdf_params": DefaultParams.to_dict(),
        },
    )
    print("rotated")
    return 0
