from __future__ import annotations

import base64
import json

import pytest

from vaultsafe_client.envelope import build_envelope
from vaultsafe_client.export import (
    DOC_FORMAT,
    DOC_VERSION,
    Bundle,
    BundleItem,
    ExportError,
    collect_bundle,
    export_bundle,
    import_bundle,
)
from vaultsafe_client.kdf import DefaultParams, derive_kek

CEK = bytes(range(32))


def test_round_trip():
    bundle = Bundle("personal", [BundleItem("github", ["work"], {"password": "s3cret!"})])
    data = export_bundle(bundle, CEK)
    assert import_bundle(data, CEK) == bundle


def test_round_trip_empty():
    bundle = Bundle("v", [])
    assert import_bundle(export_bundle(bundle, CEK), CEK) == bundle


def test_wrong_kek_rejected():
    data = export_bundle(Bundle("v", []), CEK)
    with pytest.raises(ExportError):
        import_bundle(data, bytes(range(32, 64)))


def test_export_requires_backup_kek_and_salt_together():
    salt = b"\x22" * 16
    with pytest.raises(ExportError, match="backup kek and salt must be provided together"):
        export_bundle(Bundle("v", []), CEK, backup_salt=salt)
    with pytest.raises(ExportError, match="backup kek and salt must be provided together"):
        export_bundle(Bundle("v", []), CEK, backup_kek=derive_kek("p", salt, DefaultParams))


def test_wrong_master_password_message_retained_for_saltless_bundle():
    data = export_bundle(Bundle("v", []), CEK)
    with pytest.raises(ExportError, match="wrong master password or corrupt backup"):
        import_bundle(data, bytes(range(32, 64)))


def test_empty_nonce_is_mapped_to_export_error():
    data = export_bundle(Bundle("v", []), CEK)
    header = json.loads(data.decode("utf-8"))
    header["envelope"]["nonce_c"] = ""
    with pytest.raises(ExportError, match="wrong master password or corrupt backup"):
        import_bundle(json.dumps(header).encode("utf-8"), CEK)


def test_tampered_rejected():
    data = bytearray(export_bundle(Bundle("v", [BundleItem("x", [], {"p": "y"})]), CEK))
    data[40] ^= 0xFF
    with pytest.raises(ExportError):
        import_bundle(bytes(data), CEK)


def test_crypto_value_error_is_mapped_to_export_error(monkeypatch):
    data = export_bundle(Bundle("v", []), CEK)

    def raise_crypto_value_error(envelope, kek):
        raise ValueError("simulated crypto failure")

    monkeypatch.setattr("vaultsafe_client.export.unseal_envelope", raise_crypto_value_error)
    with pytest.raises(ExportError, match="wrong master password or corrupt backup"):
        import_bundle(data, CEK)


def test_garbage_json_rejected():
    with pytest.raises(ExportError):
        import_bundle(b"not json at all", CEK)


class FakeClient:
    def __init__(self) -> None:
        self.secret = {"password": "s3cret!"}

    def list_vaults(self) -> list[dict]:
        return [{"id": 1, "name": "personal"}]

    def list_items(self, vault_id: int, *, service=None, tag=None) -> list[dict]:
        return [{"id": 7, "service": "github", "tags": ["work"]}]

    def get_secret(self, item_id) -> dict[str, str]:
        return dict(self.secret)


def test_collect_bundle():
    bundle = collect_bundle(FakeClient(), 1)
    assert bundle.vault_name == "personal"
    assert bundle.items == [BundleItem("github", ["work"], {"password": "s3cret!"})]


def test_non_dict_header_rejected():
    with pytest.raises(ExportError):
        import_bundle(b"[]", CEK)


def test_missing_envelope_rejected():
    data = export_bundle(Bundle("v", []), CEK)
    header = json.loads(data.decode("utf-8"))
    del header["envelope"]
    with pytest.raises(ExportError):
        import_bundle(json.dumps(header, sort_keys=True).encode("utf-8"), CEK)


def test_non_list_items_rejected():
    envelope = build_envelope(
        {
            "format": DOC_FORMAT,
            "version": str(DOC_VERSION),
            "vault_name": "v",
            "items": '{"key": 1}',
        },
        CEK,
    )
    data = json.dumps(
        {"format": DOC_FORMAT, "version": DOC_VERSION, "envelope": envelope.to_dict()},
        sort_keys=True,
    ).encode("utf-8")
    with pytest.raises(ExportError):
        import_bundle(data, CEK)


def test_export_import_with_backup_passphrase_round_trip():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    passphrase = "backup hunter2"
    salt = b"\x22" * 16
    data = export_bundle(
        bundle, kek, backup_kek=derive_kek(passphrase, salt, DefaultParams), backup_salt=salt
    )
    header = json.loads(data.decode("utf-8"))
    assert header["version"] == 2
    assert header["backup_salt"] == base64.b64encode(salt).decode("ascii")
    restored = import_bundle(data, kek, backup_passphrase=passphrase)
    assert restored.items[0].secrets == {"password": "s3cret"}


def test_backup_passphrase_required_when_salt_present():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    salt = b"\x22" * 16
    data = export_bundle(
        bundle, kek, backup_kek=derive_kek("p", salt, DefaultParams), backup_salt=salt
    )
    with pytest.raises(ExportError, match="passphrase required"):
        import_bundle(data, kek)


def test_wrong_backup_passphrase_fails():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    salt = b"\x22" * 16
    data = export_bundle(
        bundle, kek, backup_kek=derive_kek("right", salt, DefaultParams), backup_salt=salt
    )
    with pytest.raises(ExportError, match="wrong backup passphrase or corrupt backup"):
        import_bundle(data, kek, backup_passphrase="wrong")


def test_v1_bundle_without_salt_imports_with_account_kek():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    data = export_bundle(bundle, kek)  # no backup_kek -> account-kek header
    restored = import_bundle(data, kek)
    assert restored.items[0].secrets == {"password": "s3cret"}


def test_short_backup_salt_is_mapped_to_export_error():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    salt = b"\x22" * 16
    data = export_bundle(
        bundle, kek, backup_kek=derive_kek("p", salt, DefaultParams), backup_salt=salt
    )
    header = json.loads(data.decode("utf-8"))
    header["backup_salt"] = base64.b64encode(b"short").decode("ascii")
    with pytest.raises(ExportError, match="wrong backup passphrase or corrupt backup"):
        import_bundle(json.dumps(header).encode("utf-8"), kek, backup_passphrase="p")


def test_invalid_backup_salt_is_mapped_to_export_error():
    bundle = Bundle("vault", [BundleItem("svc", [], {"password": "s3cret"})])
    kek = b"\x11" * 32
    salt = b"\x22" * 16
    data = export_bundle(
        bundle, kek, backup_kek=derive_kek("p", salt, DefaultParams), backup_salt=salt
    )
    header = json.loads(data.decode("utf-8"))
    header["backup_salt"] = "!!!notbase64!!!"
    with pytest.raises(ExportError, match="wrong backup passphrase or corrupt backup"):
        import_bundle(json.dumps(header).encode("utf-8"), kek, backup_passphrase="p")


def test_non_int_version_rejected():
    data = export_bundle(Bundle("v", []), CEK)
    header = json.loads(data.decode("utf-8"))
    header["version"] = "2"
    with pytest.raises(ExportError, match="unsupported backup format or version"):
        import_bundle(json.dumps(header).encode("utf-8"), CEK)
