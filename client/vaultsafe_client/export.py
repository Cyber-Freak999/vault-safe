from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from argon2.exceptions import HashingError
from cryptography.exceptions import InvalidTag

from .client import VaultClient
from .envelope import Envelope, EnvelopeError, build_envelope, unseal_envelope
from .kdf import DefaultParams, derive_kek

DOC_FORMAT = "vaultsafe-backup"
DOC_VERSION = 2


class ExportError(ValueError):
    pass


@dataclass(frozen=True)
class BundleItem:
    service: str
    tags: list[str]
    secrets: dict[str, str]

    def to_dict(self) -> dict[str, object]:
        return {"service": self.service, "tags": self.tags, "secrets": self.secrets}

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> BundleItem:
        service = data.get("service")
        tags = data.get("tags", [])
        secrets = data.get("secrets")
        if not isinstance(service, str):
            raise ExportError("backup item missing 'service'")
        if not isinstance(tags, list):
            raise ExportError("backup item 'tags' must be a list")
        if not isinstance(secrets, dict):
            raise ExportError("backup item missing 'secrets'")
        return cls(
            service=service,
            tags=[str(t) for t in tags],
            secrets={str(k): str(v) for k, v in secrets.items()},
        )


@dataclass(frozen=True)
class Bundle:
    vault_name: str
    items: list[BundleItem]

    def to_dict(self) -> dict[str, object]:
        return {"vault_name": self.vault_name, "items": [i.to_dict() for i in self.items]}

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Bundle:
        vault_name = data.get("vault_name")
        items = data.get("items")
        if not isinstance(vault_name, str):
            raise ExportError("backup missing 'vault_name'")
        if not isinstance(items, list):
            raise ExportError("backup missing 'items'")
        parsed = [BundleItem.from_dict(cast(dict[str, object], entry)) for entry in items]
        return cls(vault_name=vault_name, items=parsed)


def collect_bundle(client: VaultClient, vault_id: int, vault_name: str | None = None) -> Bundle:
    if vault_name is None:
        vault_name = "vault"
        for vault in [dict(v) for v in client.list_vaults()]:
            if vault["id"] == vault_id:
                vault_name = str(vault["name"])
                break
    items = [
        BundleItem(
            service=str(item["service"]),
            tags=[str(t) for t in item.get("tags", [])],
            secrets=dict(client.get_secret(int(item["id"]))),
        )
        for item in client.list_items(vault_id)
    ]
    return Bundle(vault_name=vault_name, items=items)


def export_bundle(
    bundle: Bundle,
    kek: bytes,
    backup_kek: bytes | None = None,
    backup_salt: bytes | None = None,
) -> bytes:
    if (backup_kek is None) != (backup_salt is None):
        raise ExportError("backup kek and salt must be provided together")
    sealing_kek = backup_kek if backup_kek is not None else kek
    envelope = build_envelope(
        {
            "format": DOC_FORMAT,
            "version": str(DOC_VERSION),
            "created": datetime.now(UTC).isoformat(),
            "vault_name": bundle.vault_name,
            "items": json.dumps([i.to_dict() for i in bundle.items], sort_keys=True),
        },
        sealing_kek,
    )
    header: dict[str, Any] = {
        "format": DOC_FORMAT,
        "version": DOC_VERSION,
        "envelope": envelope.to_dict(),
    }
    if backup_kek is not None and backup_salt is not None:
        header["backup_salt"] = base64.b64encode(backup_salt).decode("ascii")
    return json.dumps(header, sort_keys=True).encode("utf-8")


def import_bundle(data: bytes, kek: bytes, backup_passphrase: str | None = None) -> Bundle:
    try:
        header = cast(dict[str, Any], json.loads(data.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExportError("backup is not valid JSON") from exc
    if not isinstance(header, dict):
        raise ExportError("unsupported backup format or version")
    version = header.get("version")
    if (
        header.get("format") != DOC_FORMAT
        or type(version) is not int
        or version not in (1, DOC_VERSION)
    ):
        raise ExportError("unsupported backup format or version")
    backup_sealed = "backup_salt" in header
    seal_error = (
        "wrong backup passphrase or corrupt backup"
        if backup_sealed
        else "wrong master password or corrupt backup"
    )
    if backup_sealed:
        if backup_passphrase is None:
            raise ExportError("backup passphrase required")
        try:
            salt = base64.b64decode(header["backup_salt"], validate=True)
            sealing_kek = derive_kek(backup_passphrase, salt, DefaultParams)
        except (TypeError, ValueError, HashingError) as exc:
            raise ExportError(seal_error) from exc
    else:
        sealing_kek = kek
    try:
        envelope = Envelope.from_dict(cast(dict[str, object], header.get("envelope")))
        fields = unseal_envelope(envelope, sealing_kek)
    except (EnvelopeError, InvalidTag, ValueError) as exc:
        raise ExportError(seal_error) from exc
    try:
        payload = json.loads(fields["items"])
        if not isinstance(payload, list) or not all(isinstance(entry, dict) for entry in payload):
            raise ExportError("backup contents are malformed")
        items = [BundleItem.from_dict(cast(dict[str, object], entry)) for entry in payload]
    except (json.JSONDecodeError, ExportError) as exc:
        raise ExportError("backup contents are malformed") from exc
    return Bundle(vault_name=fields["vault_name"], items=items)
