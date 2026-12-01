from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from vaultsafe_client import cli
from vaultsafe_client.client import RotationError
from vaultsafe_client.commands import rotate
from vaultsafe_client.config import Config

GOOD_PASSWORDS = ("NewP@ssword1234", "NewP@ssword1234")


class StubClient:
    def __init__(self, *, error: RotationError | None = None) -> None:
        self.error = error
        self.rotated: list[str] = []

    def rotate_master_password(self, new_password: str) -> None:
        self.rotated.append(new_password)
        if self.error is not None:
            raise self.error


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
    client: StubClient,
    passwords: tuple[str, str] = GOOD_PASSWORDS,
) -> int:
    monkeypatch.setattr(cli, "login", lambda _config: client)
    prompts = iter(passwords)
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: next(prompts))
    return rotate.run(_args(tmp_path))


def test_register_rejects_vault_override(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit):
        _args(tmp_path, "--vault", "3")
    assert "--vault" in capsys.readouterr().err


def test_rotate_delegates_to_client(tmp_path: Path, monkeypatch, capsys) -> None:
    client = StubClient()

    assert _run_rotate(tmp_path, monkeypatch, client) == 0
    assert client.rotated == ["NewP@ssword1234"]
    captured = capsys.readouterr()
    assert "rotated" in captured.out
    assert captured.err == ""


def test_rotate_rotation_error_exits_one(tmp_path: Path, monkeypatch, capsys) -> None:
    client = StubClient(
        error=RotationError(
            "rotation failed; restored old password; no changes made",
            rollback_failed=False,
        )
    )

    assert _run_rotate(tmp_path, monkeypatch, client) == 1
    captured = capsys.readouterr()
    assert captured.err.splitlines() == [
        "error: rotation failed; restored old password; no changes made"
    ]
    assert "rotated" not in captured.out


def test_rotate_rollback_failure_reports_manual_recovery(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    client = StubClient(
        error=RotationError(
            "rollback failed after rotation error; some items may require re-rotation",
            rollback_failed=True,
        )
    )

    assert _run_rotate(tmp_path, monkeypatch, client) == 1
    errors = capsys.readouterr().err
    assert (
        "error: rollback failed after rotation error; some items may require re-rotation" in errors
    )
    assert "restored old password; no changes made" not in errors


def test_rotate_password_mismatch_exits_one(tmp_path: Path, monkeypatch, capsys) -> None:
    client = StubClient()

    assert _run_rotate(tmp_path, monkeypatch, client, ("NewP@ssword1234", "Different1234!")) == 1
    assert "do not match" in capsys.readouterr().err
    assert client.rotated == []


def test_rotate_rejects_weak_password(tmp_path: Path, monkeypatch, capsys) -> None:
    client = StubClient()

    assert _run_rotate(tmp_path, monkeypatch, client, ("weak", "weak")) == 1
    errors = capsys.readouterr().err
    assert "error: password too short" in errors
    assert "error: password needs more character variety" in errors
    assert client.rotated == []
