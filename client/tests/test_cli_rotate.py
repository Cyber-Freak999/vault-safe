from __future__ import annotations

import argparse
import base64
from pathlib import Path
from typing import Any

import pytest

from vaultsafe_client import cli
from vaultsafe_client.commands import rotate
from vaultsafe_client.config import Config
from vaultsafe_client.kdf import DefaultParams

GOOD_PASSWORDS = ("NewP@ssword1234", "NewP@ssword1234")


class FakeClient:
    def __init__(
        self,
        *,
        fail_update_item: int | None = None,
        fail_change_password: bool = False,
        fail_rollback_item: int | None = None,
    ) -> None:
        self.old_kek = b"\x11" * 32
        self._kek = self.old_kek
        self.vaults: list[dict[str, Any]] = [
            {"id": 1, "name": "personal"},
            {"id": 2, "name": "work"},
        ]
        self.items_by_vault: dict[int, list[dict[str, Any]]] = {
            1: [
                {"id": 7, "service": "github", "tags": []},
                {"id": 8, "service": "email", "tags": []},
            ],
            2: [{"id": 9, "service": "wiki", "tags": []}],
        }
        self.secrets: dict[int, dict[str, str]] = {
            7: {"password": "s3cret"},
            8: {"password": "other"},
            9: {"password": "work"},
        }
        self.updated: list[tuple[int, dict[str, str]]] = []
        self.update_keks: list[bytes] = []
        self.rollback_attempts: list[int] = []
        self.password_changes: list[dict[str, Any]] = []
        self.events: list[str] = []
        self.fail_update_item = fail_update_item
        self.fail_change_password = fail_change_password
        self.fail_rollback_item = fail_rollback_item

    def current_kek(self) -> bytes:
        return self._kek

    def list_vaults(self) -> list[dict[str, Any]]:
        self.events.append("vaults")
        return self.vaults

    def list_items(self, vault_id: int) -> list[dict[str, Any]]:
        self.events.append(f"list:{vault_id}")
        return self.items_by_vault[vault_id]

    def get_secret(self, item_id: int) -> dict[str, str]:
        assert self._kek == self.old_kek
        self.events.append(f"get:{item_id}")
        return dict(self.secrets[item_id])

    def update_item(
        self,
        item_id: int,
        *,
        service: str | None = None,
        secret_fields: dict[str, str] | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        new_kek = self._kek != self.old_kek
        if not new_kek:
            self.rollback_attempts.append(item_id)
            if item_id == self.fail_rollback_item:
                raise RuntimeError("rollback failed")
        elif item_id == self.fail_update_item:
            raise RuntimeError("update failed")
        self.updated.append((item_id, secret_fields or {}))
        self.update_keks.append(self._kek)
        self.events.append(f"update:{item_id}:{'new' if new_kek else 'old'}")
        return {"id": item_id}

    def change_password(
        self,
        *,
        kdf_salt: bytes,
        verifier_salt: bytes,
        verifier: bytes,
        kdf_params: Any,
    ) -> None:
        if self.fail_change_password:
            raise RuntimeError("verifier update failed")
        self.password_changes.append(
            {
                "kdf_salt": base64.b64encode(kdf_salt).decode("ascii"),
                "verifier_salt": base64.b64encode(verifier_salt).decode("ascii"),
                "verifier": base64.b64encode(verifier).decode("ascii"),
                "kdf_params": kdf_params.to_dict(),
            }
        )
        self.events.append("change-password")


def _args(tmp_path: Path, *extra: str) -> argparse.Namespace:
    cfg = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(cfg)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    rotate.register(sub)
    args = parser.parse_args(["rotate", *extra])
    args.config = cfg
    return args


def _run_rotate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
    passwords: tuple[str, str] = GOOD_PASSWORDS,
) -> int:
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    prompts = iter(passwords)
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: next(prompts))
    return rotate.run(_args(tmp_path))


def test_register_rejects_vault_override(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit):
        _args(tmp_path, "--vault", "3")
    assert "--vault" in capsys.readouterr().err


def test_rotate_rewraps_every_item_before_rotating_verifier(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    client = FakeClient()

    assert _run_rotate(tmp_path, monkeypatch, client) == 0
    assert client.updated == [
        (7, {"password": "s3cret"}),
        (8, {"password": "other"}),
        (9, {"password": "work"}),
    ]
    assert all(kek != client.old_kek for kek in client.update_keks)
    assert len(client.password_changes) == 1
    payload = client.password_changes[0]
    assert set(payload) == {"kdf_salt", "verifier_salt", "verifier", "kdf_params"}
    assert payload["kdf_params"] == DefaultParams.to_dict()
    for key in ("kdf_salt", "verifier_salt", "verifier"):
        assert base64.b64decode(payload[key], validate=True)
    assert client.events == [
        "vaults",
        "list:1",
        "get:7",
        "get:8",
        "list:2",
        "get:9",
        "update:7:new",
        "update:8:new",
        "update:9:new",
        "change-password",
    ]
    assert "rotated" in capsys.readouterr().out


def test_rotate_update_failure_restores_old_kek_on_all_items(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    client = FakeClient(fail_update_item=8)

    assert _run_rotate(tmp_path, monkeypatch, client) == 1
    assert client._kek == client.old_kek
    assert client.password_changes == []
    assert "change-password" not in client.events
    assert client.rollback_attempts == [7, 8, 9]
    assert all(kek == client.old_kek for kek in client.update_keks[-3:])
    assert client.events[-3:] == ["update:7:old", "update:8:old", "update:9:old"]
    assert "restored old password; no changes made" in capsys.readouterr().err


def test_rotate_verifier_failure_restores_old_kek_on_all_items(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    client = FakeClient(fail_change_password=True)

    assert _run_rotate(tmp_path, monkeypatch, client) == 1
    assert client._kek == client.old_kek
    assert client.rollback_attempts == [7, 8, 9]
    assert all(kek == client.old_kek for kek in client.update_keks[-3:])
    assert client.events[-3:] == ["update:7:old", "update:8:old", "update:9:old"]
    assert "restored old password; no changes made" in capsys.readouterr().err


def test_rotate_reports_manual_recovery_when_rollback_fails(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    client = FakeClient(fail_change_password=True, fail_rollback_item=7)

    assert _run_rotate(tmp_path, monkeypatch, client) == 1
    assert client.rollback_attempts == [7, 8, 9]
    errors = capsys.readouterr().err
    assert "rollback failed after rotation error; some items may require re-rotation" in errors
    assert "restored old password; no changes made" not in errors


def test_rotate_password_mismatch_exits_one(tmp_path: Path, monkeypatch, capsys) -> None:
    client = FakeClient()

    assert _run_rotate(tmp_path, monkeypatch, client, ("NewP@ssword1234", "Different1234!")) == 1
    assert "do not match" in capsys.readouterr().err
    assert client.updated == []
    assert client.password_changes == []


def test_rotate_rejects_weak_password(tmp_path: Path, monkeypatch, capsys) -> None:
    client = FakeClient()

    assert _run_rotate(tmp_path, monkeypatch, client, ("weak", "weak")) == 1
    errors = capsys.readouterr().err
    assert "error: password too short" in errors
    assert "error: password needs more character variety" in errors
    assert client.updated == []
    assert client.password_changes == []
