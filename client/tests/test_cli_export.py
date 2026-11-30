# client/tests/test_cli_export.py
from __future__ import annotations

import argparse
from pathlib import Path

from vaultsafe_client import cli
from vaultsafe_client.commands import export_cmd
from vaultsafe_client.config import Config
from vaultsafe_client.export import Bundle
from vaultsafe_client.kdf import DefaultParams, derive_kek


def test_run_writes_backup(tmp_path: Path, monkeypatch, capsys):
    class FakeClient:
        def current_kek(self) -> bytes:
            return bytes(range(32))

    monkeypatch.setattr(cli, "login", lambda _cfg: FakeClient())
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(export_cmd.export, "collect_bundle", lambda *a: Bundle("personal", []))
    monkeypatch.setattr(export_cmd.export, "export_bundle", lambda b, k: b"DATA")

    path = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(path)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    export_cmd.register(sub)
    args = parser.parse_args(["export", str(tmp_path / "backup.json")])
    args.config = path
    assert export_cmd.run(args) == 0
    assert (tmp_path / "backup.json").read_bytes() == b"DATA"
    assert "backup written" in capsys.readouterr().out


def test_run_default_path(tmp_path: Path, monkeypatch, capsys):
    class FakeClient:
        def current_kek(self) -> bytes:
            return bytes(range(32))

    monkeypatch.setattr(cli, "login", lambda _cfg: FakeClient())
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(export_cmd.export, "collect_bundle", lambda *a: Bundle("personal", []))
    monkeypatch.setattr(export_cmd.export, "export_bundle", lambda b, k: b"DATA")

    path = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(path)
    monkeypatch.chdir(tmp_path)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    export_cmd.register(sub)
    args = parser.parse_args(["export"])
    args.config = path
    assert export_cmd.run(args) == 0
    written = [p for p in tmp_path.iterdir() if p.name.startswith("vaultsafe-backup-personal-")]
    assert written and written[0].read_bytes() == b"DATA"


def test_export_prompts_backup_passphrase(tmp_path: Path, monkeypatch):
    created: dict[str, object] = {}

    class FakeClient:
        def current_kek(self) -> bytes:
            return b"\x11" * 32

    def fake_export_bundle(
        bundle: Bundle,
        kek: bytes,
        backup_kek: bytes | None = None,
        backup_salt: bytes | None = None,
    ) -> bytes:
        created["backup_kek"] = backup_kek
        created["backup_salt"] = backup_salt
        return b"DATA"

    prompts = iter(["hunter2", "hunter2"])
    monkeypatch.setattr(cli, "login", lambda _cfg: FakeClient())
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(export_cmd.export, "collect_bundle", lambda *a: Bundle("personal", []))
    monkeypatch.setattr(export_cmd.export, "export_bundle", fake_export_bundle)
    monkeypatch.setattr(export_cmd.getpass, "getpass", lambda _p: next(prompts))

    config_path = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(config_path)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    export_cmd.register(sub)
    args = parser.parse_args(["export", str(tmp_path / "backup.json"), "--backup-passphrase"])
    args.config = config_path
    assert export_cmd.run(args) == 0

    backup_salt = created["backup_salt"]
    assert isinstance(backup_salt, bytes)
    assert created["backup_kek"] == derive_kek("hunter2", backup_salt, DefaultParams)
    assert list(prompts) == []


def test_export_backup_passphrase_mismatch(tmp_path: Path, monkeypatch, capsys):
    class FakeClient:
        def current_kek(self) -> bytes:
            return b"\x11" * 32

    def fail_export_bundle(*a, **k) -> bytes:
        raise AssertionError("export_bundle must not be called on mismatch")

    prompts = iter(["hunter2", "hunter3"])
    monkeypatch.setattr(cli, "login", lambda _cfg: FakeClient())
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(export_cmd.export, "collect_bundle", lambda *a: Bundle("personal", []))
    monkeypatch.setattr(export_cmd.export, "export_bundle", fail_export_bundle)
    monkeypatch.setattr(export_cmd.getpass, "getpass", lambda _p: next(prompts))

    config_path = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(config_path)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    export_cmd.register(sub)
    args = parser.parse_args(["export", str(tmp_path / "backup.json"), "--backup-passphrase"])
    args.config = config_path
    assert export_cmd.run(args) == 1
    assert "passphrases do not match" in capsys.readouterr().err
    assert not (tmp_path / "backup.json").exists()
