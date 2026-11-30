# client/vaultsafe_client/commands/export_cmd.py
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import cli, export
from ..kdf import DefaultParams, derive_kek, generate_salt


def register(subparsers: Any) -> None:
    p = subparsers.add_parser("export", help="write an encrypted backup")
    p.add_argument("path", nargs="?", default=None, help="output file path")
    p.add_argument("--vault", type=int, default=None, help="vault id override")
    p.add_argument(
        "--backup-passphrase",
        action="store_true",
        help="seal the backup with a passphrase",
    )
    p.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    config = cli.load_config(args.config)
    client = cli.login(config)
    vault_id = cli.resolve_vault(config, client, args.config, explicit=args.vault)
    backup_kek: bytes | None = None
    backup_salt: bytes | None = None
    if args.backup_passphrase:
        passphrase = getpass.getpass("Backup passphrase: ")
        if passphrase != getpass.getpass("Confirm backup passphrase: "):
            print("error: passphrases do not match", file=sys.stderr)
            return 1
        backup_salt = generate_salt()
        backup_kek = derive_kek(passphrase, backup_salt, DefaultParams)
    try:
        bundle = export.collect_bundle(client, vault_id)
        if backup_kek is not None and backup_salt is not None:
            data = export.export_bundle(bundle, client.current_kek(), backup_kek, backup_salt)
        else:
            data = export.export_bundle(bundle, client.current_kek())
    except export.ExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    path = Path(args.path) if args.path else default_path(bundle.vault_name)
    path.write_bytes(data)
    print(f"backup written to {path}")
    return 0


def default_path(vault_name: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(f"vaultsafe-backup-{vault_name}-{stamp}.json")
