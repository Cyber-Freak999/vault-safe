from __future__ import annotations

import argparse
import base64
from pathlib import Path
from typing import Any

from vaultsafe_client import cli
from vaultsafe_client.commands import rotate
from vaultsafe_client.config import Config
from vaultsafe_client.kdf import DefaultParams


class FakeClient:
    def __init__(self) -> None:
        self.old_kek = b"\x11" * 32
        self._kek = self.old_kek
        self.updated: list[tuple[int, dict[str, str]]] = []
        self.posted: dict[str, Any] | None = None
        self.events: list[str] = []

    def current_kek(self) -> bytes:
        return self._kek

    def list_vaults(self) -> list[dict[str, Any]]:
        return [{"id": 1, "name": "personal"}]

    def list_items(self, vault_id: int) -> list[dict[str, Any]]:
        self.events.append(f"list:{vault_id}")
        return [{"id": 7, "service": "github", "tags": []}]

    def get_secret(self, item_id: int) -> dict[str, str]:
        assert self._kek == self.old_kek
        self.events.append(f"get:{item_id}")
        return {"password": "s3cret"}

    def update_item(
        self,
        item_id: int,
        *,
        service: str | None = None,
        secret_fields: dict[str, str] | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        assert self._kek != self.old_kek
        self.updated.append((item_id, secret_fields or {}))
        self.events.append(f"update:{item_id}")
        return {"id": item_id}

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> dict[str, Any]:
        self.posted = {"method": method, "url": url, "json": json}
        self.events.append("post")
        return {}


def _args(tmp_path: Path, *extra: str) -> argparse.Namespace:
    cfg = tmp_path / "config.toml"
    Config(base_url="http://x", username="alice", default_vault=1).save(cfg)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    rotate.register(sub)
    args = parser.parse_args(["rotate", *extra])
    args.config = cfg
    return args


def test_register_accepts_vault_override(tmp_path: Path) -> None:
    assert _args(tmp_path, "--vault", "3").vault == 3


def test_rotate_rewraps_and_rotates(tmp_path: Path, monkeypatch, capsys) -> None:
    client = FakeClient()
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    prompts = iter(["NewP@ssword1234", "NewP@ssword1234"])
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: next(prompts))

    assert rotate.run(_args(tmp_path)) == 0
    assert client.updated == [(7, {"password": "s3cret"})]
    assert client.posted is not None
    assert client.posted["method"] == "POST"
    assert client.posted["url"] == "/api/auth/change-password"
    payload = client.posted["json"]
    assert set(payload) == {"kdf_salt", "verifier_salt", "verifier", "kdf_params"}
    assert payload["kdf_params"] == DefaultParams.to_dict()
    for key in ("kdf_salt", "verifier_salt", "verifier"):
        assert base64.b64decode(payload[key], validate=True)
    assert client.events == ["list:1", "get:7", "update:7", "post"]
    assert "rotated" in capsys.readouterr().out


def test_rotate_password_mismatch_exits_one(tmp_path: Path, monkeypatch, capsys) -> None:
    client = FakeClient()
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    prompts = iter(["NewP@ssword1234", "Different1234!"])
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: next(prompts))

    assert rotate.run(_args(tmp_path)) == 1
    assert "do not match" in capsys.readouterr().err
    assert client.updated == []
    assert client.posted is None


def test_rotate_rejects_weak_password(tmp_path: Path, monkeypatch, capsys) -> None:
    client = FakeClient()
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    prompts = iter(["weak", "weak"])
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: next(prompts))

    assert rotate.run(_args(tmp_path)) == 1
    errors = capsys.readouterr().err
    assert "error: password too short" in errors
    assert "error: password needs more character variety" in errors
    assert client.updated == []
    assert client.posted is None
