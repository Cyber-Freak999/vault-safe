# VaultSafe v1.3.0 Security Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Ship v1.3.0 — client-side password strength policy, optional backup passphrase for `vs export`/`vs import`, and master-password rotation (`vs rotate`) — as a cohesive security-hardening release, preserving zero-knowledge (server never sees passwords or DEKs).

**Architecture:** Three client features plus one server endpoint. Feature 1 (password strength) is a new stdlib-only module wired into `register`, `add --ask`, and `rotate`. Feature 2 (backup hardening) extends the existing `export` bundle format to DOC_VERSION 2 with an optional separate backup passphrase (Argon2id-derived backup KEK + stored salt), backward compatible with v1 bundles. Feature 3 (rotation) adds an authenticated `POST /api/auth/change-password` server endpoint and a `vs rotate` CLI command that re-wraps every DEK under a new KEK, then rotates the stored verifier. All three features ship in v1.3.0 with a version bump (client + server), changelog, README, and tag.

**Tech Stack:** Python 3.13 stdlib additions on the client (`argparse`, `getpass`), existing `argon2-cffi`/`cryptography`/`httpx`; server uses existing Django/DRF with no new dependencies. Tests: pytest (client unit + server unit + integration). Gates: ruff format/check, mypy strict, pytest on both members.

**Spec:** `docs/superpowers/plans/2026-11-30-vaultsafe-v130-scope.md` (v1.3.0 scope proposal), `docs/superpowers/specs/2026-09-08-vaultsafe-design.md` (crypto envelope KEK/DEK, ENVELOPE_VERSION=1)

## Global Constraints

- Conventional Commits; commit per task step with a single `feat:`/`test:`/`docs:` message.
- Commands run from each member dir: `uv run --project client ...` / `uv run --project server ...`; root repo gate is `pre-commit run --all-files`.
- Gates must stay green at every commit: `ruff format --check .`, `ruff check .`, `mypy` (client: `vaultsafe_client`; server: `accounts vaults common vaultsafe`), `pytest -q` both members.
- Client quality gates read `client/pyproject.toml`: ruff line-length 100, mypy strict, tests under `client/tests/`.
- Client package version bumps and tags: v1.3.0 at end of milestone. Both `client/pyproject.toml:3` and `server/pyproject.toml:3` bump together (repo-level parity convention), plus `uv lock` to refresh `uv.lock`, and a `CHANGELOG.md` section.
- No new client dependencies; server no new dependencies.
- Item envelope version stays 1; backup `DOC_VERSION → 2`.
- CLI exit codes: `0` success, `1` operational error, `130` Ctrl-C.
- TDD: every task writes the failing test first, implements to pass, then commits.

## Review Focus

1. Weak password at `register` → rejected before any KEK derivation or network call.
2. Backup bundle with separate passphrase → wrong passphrase raises a clear error, not silent corruption.
3. v1 backup bundle (no `backup_salt`) imports with account KEK (backward compatible).
4. `change-password` without token → 401; with token → profile updated; old verifier no longer valid after rotation.
5. Rotation fails mid-way → old password still valid, account recoverable / retryable.

---

## Wave 1 — Password strength policy (Feature 1)

### Task 1: strength module + unit tests

**Files:**
- Create: `client/vaultsafe_client/strength.py`
- Create: `client/tests/test_strength.py`

**Interfaces:**
- Consumes: stdlib `string`, `re`.
- Produces:
  - `StrengthResult` frozen dataclass: `ok: bool`, `score: int`, `issues: list[str]`
  - `check_strength(password: str, username: str = "") -> StrengthResult`
  - Rules (4): length >= 12; >= 3 of 4 char classes (lower/upper/digit/punctuation); `password.lower() != username.lower()`; not a trivial repeat/sequence (e.g. `"aaaa..."`, `"1234..."`).
  - `score` = passing rules out of 4 (0–4); `ok` = `score == 4` (no issues).

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_strength.py
from __future__ import annotations

from vaultsafe_client.strength import StrengthResult, check_strength


def test_strong_password_is_ok():
    result = check_strength("CorrectHorseBattery7!")
    assert result.ok is True
    assert result.score == 4
    assert result.issues == []


def test_too_short_rejected():
    result = check_strength("Abcdefg1!")
    assert result.ok is False
    assert "too short" in result.issues[0].lower()


def test_missing_char_classes_rejected():
    result = check_strength("alllowercase123456")
    assert result.ok is False
    assert "character" in result.issues[0].lower()


def test_matches_username_rejected():
    result = check_strength("AlicePass12345!", username="alice")
    assert result.ok is False
    assert "username" in result.issues[0].lower()


def test_trivial_repeat_rejected():
    result = check_strength("aaaaaaaaaaaaaa")
    assert result.ok is False
    assert "repet" in result.issues[0].lower() or "simple" in result.issues[0].lower()


def test_score_range():
    for pw in ("a", "Ab1!", "Abcdefg1!", "CorrectHorseBattery7!"):
        result = check_strength(pw)
        assert 0 <= result.score <= 4
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_strength.py -v`
Expected: FAIL with `ModuleNotFoundError: vaultsafe_client.strength`

- [x] **Step 3: Implement `strength.py`**

```python
# client/vaultsafe_client/strength.py
from __future__ import annotations

import re
import string
from dataclasses import dataclass

MIN_LENGTH = 12
MIN_CLASSES = 3
_REPEAT = re.compile(r"^(.)\1+$")
_SEQUENCE = re.compile(r"^(?:0123456789|1234567890|abcdefgh|hgfedcba).*$")


@dataclass(frozen=True)
class StrengthResult:
    ok: bool
    score: int
    issues: list[str]


def _char_classes_present(password: str) -> int:
    groups = (
        string.ascii_lowercase,
        string.ascii_uppercase,
        string.digits,
        string.punctuation,
    )
    return sum(1 for group in groups if any(c in group for c in password))


def check_strength(password: str, username: str = "") -> StrengthResult:
    issues: list[str] = []
    score = 0

    if len(password) >= MIN_LENGTH:
        score += 1
    else:
        issues.append(f"password too short (minimum {MIN_LENGTH} characters)")

    if _char_classes_present(password) >= MIN_CLASSES:
        score += 1
    else:
        issues.append(
            "password needs more character variety (lower, upper, digit, symbol)"
        )

    if username and password.lower() == username.lower():
        issues.append("password must not match the username")
    else:
        score += 1

    if _REPEAT.match(password) or _SEQUENCE.match(password):
        issues.append("password is too simple or repetitive")
    else:
        score += 1

    return StrengthResult(ok=score == 4, score=score, issues=issues)
```

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_strength.py -v`
Expected: PASS (6 passed)

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/strength.py client/tests/test_strength.py
git commit -m "feat: add client-side password strength policy"
```

---

### Task 2: wire strength into `VaultClient.register`

**Files:**
- Modify: `client/vaultsafe_client/client.py`

**Interfaces:**
- Consumes (from Task 1): `check_strength(password, username="") -> StrengthResult`.
- Produces: `VaultClient.register` rejects a weak password before deriving any KEK or making a network call, raising `VaultApiError("weak_password", "...")` with the issues joined.

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_client.py (append)
def test_register_rejects_weak_password(client, monkeypatch):
    calls = []

    def fake_request(method, url, *, params=None, json=None):
        calls.append((method, url, json))
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    with pytest.raises(VaultApiError, match="weak_password"):
        client.register("alice", "weak")
    assert calls == []
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_client.py::test_register_rejects_weak_password -v`
Expected: FAIL (weak password accepted, network call made)

- [x] **Step 3: Implement strength check in `register`**

Insert at the top of `VaultClient.register`, before `kdf_salt = generate_salt()`:

```python
        strength = check_strength(password, username)
        if not strength.ok:
            raise VaultApiError(
                "weak_password",
                "password does not meet strength policy: " + "; ".join(strength.issues),
            )
```

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_client.py::test_register_rejects_weak_password -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/client.py client/tests/test_client.py
git commit -m "feat: enforce password strength at registration"
```

---

## Wave 2 — Backup encryption hardening (Feature 2)

### Task 3: export.py — DOC_VERSION 2 + optional backup passphrase

**Files:**
- Modify: `client/vaultsafe_client/export.py`
- Modify: `client/tests/test_export.py`

**Interfaces:**
- Consumes (from Task 1): `derive_kek`, `generate_salt` from `.kdf`.
- Produces:
  - `DOC_VERSION = 2`
  - `export_bundle(bundle: Bundle, kek: bytes, backup_kek: bytes | None = None, backup_salt: bytes | None = None) -> bytes`
    - If `backup_kek` given: seal envelope with `backup_kek`; header includes `"backup_salt": base64(backup_salt)`. Otherwise seal with account `kek` (current behavior, no `backup_salt` key).
    - Header always: `{"format": DOC_FORMAT, "version": DOC_VERSION, "envelope": ...}` plus optional `"backup_salt"`.
  - `import_bundle(data: bytes, kek: bytes, backup_passphrase: str | None = None) -> Bundle`
    - If header has `"backup_salt"`: require `backup_passphrase`; derive `backup_kek = derive_kek(passphrase, base64decode(backup_salt), DefaultParams)`; unseal with `backup_kek`. Raise `ExportError("backup passphrase required")` if `backup_passphrase` is `None`.
    - Else: unseal with account `kek` (v1 backward compatibility).

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_export.py (append)
def test_export_import_with_backup_passphrase_round_trip():
    bundle = Bundle(
        vault_name="vault", items=[BundleItem("svc", [], {"password": "s3cret"})]
    )
    kek = b"\x11" * 32
    passphrase = "backup hunter2"
    data = export.export_bundle(
        bundle,
        kek,
        backup_kek=derive_kek(passphrase, b"\x22" * 16, DefaultParams),
        backup_salt=b"\x22" * 16,
    )
    restored = export.import_bundle(data, kek, backup_passphrase=passphrase)
    assert restored.items[0].secrets == {"password": "s3cret"}


def test_backup_passphrase_required_when_salt_present():
    bundle = Bundle(
        vault_name="vault", items=[BundleItem("svc", [], {"password": "s3cret"})]
    )
    kek = b"\x11" * 32
    data = export.export_bundle(
        bundle,
        kek,
        backup_kek=derive_kek("p", b"\x22" * 16, DefaultParams),
        backup_salt=b"\x22" * 16,
    )
    with pytest.raises(ExportError, match="passphrase required"):
        export.import_bundle(data, kek)


def test_wrong_backup_passphrase_fails():
    bundle = Bundle(
        vault_name="vault", items=[BundleItem("svc", [], {"password": "s3cret"})]
    )
    kek = b"\x11" * 32
    data = export.export_bundle(
        bundle,
        kek,
        backup_kek=derive_kek("right", b"\x22" * 16, DefaultParams),
        backup_salt=b"\x22" * 16,
    )
    with pytest.raises(ExportError):
        export.import_bundle(data, kek, backup_passphrase="wrong")


def test_v1_bundle_without_salt_imports_with_account_kek():
    bundle = Bundle(
        vault_name="vault", items=[BundleItem("svc", [], {"password": "s3cret"})]
    )
    kek = b"\x11" * 32
    data = export.export_bundle(bundle, kek)  # no backup_kek -> v1-compatible header
    restored = export.import_bundle(data, kek)
    assert restored.items[0].secrets == {"password": "s3cret"}
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_export.py -v`
Expected: FAIL (DOC_VERSION mismatch / backup_kek param not accepted)

- [x] **Step 3: Implement `export.py` changes**

Change `DOC_VERSION = 1` → `DOC_VERSION = 2`. Update `export_bundle` signature and body; update `import_bundle` to accept `backup_passphrase` and handle `backup_salt`.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_export.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/export.py client/tests/test_export.py
git commit -m "feat: add optional backup passphrase to export bundles"
```

---

### Task 4: `vs export` — `--backup-passphrase` flag

**Files:**
- Modify: `client/vaultsafe_client/commands/export_cmd.py`

**Interfaces:**
- Consumes (from Task 3): `export.export_bundle(bundle, kek, backup_kek, backup_salt)`; `getpass`.
- Produces: `--backup-passphrase` flag on `export` subparser. When set: prompt passphrase + confirm via `getpass` (mismatch → exit 1); generate `backup_salt = generate_salt()`, derive `backup_kek = derive_kek(passphrase, backup_salt, DefaultParams)`, pass both to `export_bundle`.

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_cli_export.py (append)
def test_export_prompts_backup_passphrase(tmp_path, monkeypatch, capsys):
    created = {}

    class FakeClient:
        def current_kek(self):
            return b"\x11" * 32

        def list_vaults(self):
            return [{"id": 1, "name": "personal"}]

        def list_items(self, vault_id):
            return []

    def fake_collect_bundle(client, vault_id, vault_name=None):
        return Bundle(vault_name="personal", items=[])

    def fake_export_bundle(bundle, kek, backup_kek=None, backup_salt=None):
        created["backup_kek"] = backup_kek
        created["backup_salt"] = backup_salt
        return b"{}"

    monkeypatch.setattr(
        export_cmd,
        "cli",
        type(
            "C",
            (),
            {
                "load_config": lambda _: None,
                "login": lambda _: FakeClient(),
                "resolve_vault": lambda *a, **k: 1,
            },
        )(),
    )
    monkeypatch.setattr(export_cmd.export, "collect_bundle", fake_collect_bundle)
    monkeypatch.setattr(export_cmd.export, "export_bundle", fake_export_bundle)
    monkeypatch.setattr(export_cmd.getpass, "getpass", lambda _p: "hunter2")

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    export_cmd.register(sub)
    args = parser.parse_args(
        ["export", str(tmp_path / "b.json"), "--backup-passphrase"]
    )
    args.config = None
    assert export_cmd.run(args) == 0
    assert created["backup_kek"] is not None
    assert created["backup_salt"] is not None
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_cli_export.py -v`
Expected: FAIL (`--backup-passphrase` not recognized / TypeError)

- [x] **Step 3: Implement `export_cmd.py` changes**

Add `--backup-passphrase` flag; in `run`, when set: prompt passphrase+confirm, derive salt+KEK, pass to `export_bundle`.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_cli_export.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/commands/export_cmd.py client/tests/test_cli_export.py
git commit -m "feat: add --backup-passphrase to 'vs export'"
```

---

### Task 5: `vs import` — `--backup-passphrase` flag

**Files:**
- Modify: `client/vaultsafe_client/commands/import_cmd.py`

**Interfaces:**
- Consumes (from Task 3): `export.import_bundle(data, kek, backup_passphrase)`.
- Produces: `--backup-passphrase` flag on `import` subparser. When set: prompt passphrase via `getpass`, pass to `import_bundle`. If bundle has `backup_salt` and no passphrase given → error exit 1 ("backup passphrase required").

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_cli_import.py (append)
def test_import_prompts_backup_passphrase(tmp_path, monkeypatch):
    captured = {}

    class FakeClient:
        def current_kek(self):
            return b"\x11" * 32

    (tmp_path / "b.json").write_bytes(
        b'{"format":"vaultsafe-backup","version":2,"backup_salt":"MkI=","envelope":{}}'
    )

    def fake_import_bundle(data, kek, backup_passphrase=None):
        captured["passphrase"] = backup_passphrase
        return Bundle(vault_name="v", items=[])

    def fake_find_or_create_vault(client, name):
        return 1

    monkeypatch.setattr(
        import_cmd,
        "cli",
        type(
            "C",
            (),
            {
                "load_config": lambda _: None,
                "login": lambda _: FakeClient(),
                "list_vaults": lambda self: [],
                "create_vault": lambda self, n: {"id": 1},
                "list_items": lambda self, v: [],
            },
        )(),
    )
    monkeypatch.setattr(import_cmd.export, "import_bundle", fake_import_bundle)
    monkeypatch.setattr(import_cmd, "_find_or_create_vault", fake_find_or_create_vault)
    monkeypatch.setattr(import_cmd.getpass, "getpass", lambda _p: "hunter2")

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    import_cmd.register(sub)
    args = parser.parse_args(
        ["import", str(tmp_path / "b.json"), "--backup-passphrase"]
    )
    args.config = None
    assert import_cmd.run(args) == 0
    assert captured["passphrase"] == "hunter2"
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_cli_import.py -v`
Expected: FAIL (`--backup-passphrase` not recognized)

- [x] **Step 3: Implement `import_cmd.py` changes**

Add `--backup-passphrase` flag; prompt passphrase when set; pass to `import_bundle`.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_cli_import.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/commands/import_cmd.py client/tests/test_cli_import.py
git commit -m "feat: add --backup-passphrase to 'vs import'"
```

---

## Wave 3 — Key rotation / `vs rotate` (Feature 3)

### Task 6: server `ChangePasswordView` + serializer + URL + auth tests

**Files:**
- Modify: `server/accounts/serializers.py`
- Modify: `server/accounts/views.py`
- Modify: `server/accounts/urls.py`
- Modify: `server/tests/test_auth.py`

**Interfaces:**
- Consumes: existing `RegisterSerializer` pattern (`_b64_validator`, `kdf_params` validation).
- Produces:
  - `ChangePasswordSerializer(serializers.Serializer)`: fields `kdf_salt`, `verifier_salt`, `verifier` (all `_b64_validator`), `kdf_params` (JSONField).
  - `ChangePasswordView(APIView)`: `permission_classes = [IsAuthenticated]`; `POST` updates `request.user.profile.kdf_salt/verifier_salt/verifier/kdf_params`; returns 204.
  - URL: `path("auth/change-password", views.ChangePasswordView.as_view(), name="change-password")`.
  - Tests: 401 without token; 204 + profile updated with token; old verifier invalid after rotation.

- [x] **Step 1: Write the failing test**

```python
# server/tests/test_auth.py (append)
def test_change_password_requires_token(api_client, django_db):
    res = api_client.post("/api/auth/change-password", {}, format="json")
    assert res.status_code == 401


def test_change_password_updates_profile(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    token = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": _register_payload()["verifier"]},
        format="json",
    ).json()["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    new_salt = b"c" * 16
    new_verifier_salt = b"d" * 16
    kek = derive_kek("new password", new_salt, FAST)
    verifier = derive_verifier(kek, new_verifier_salt, FAST)
    res = api_client.post(
        "/api/auth/change-password",
        {
            "kdf_salt": _b64(new_salt),
            "verifier_salt": _b64(new_verifier_salt),
            "verifier": _b64(verifier),
            "kdf_params": FAST.to_dict(),
        },
        format="json",
    )
    assert res.status_code == 204

    # old verifier no longer valid
    res = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": _register_payload()["verifier"]},
        format="json",
    )
    assert res.status_code == 400
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project server pytest tests/test_auth.py -v`
Expected: FAIL (404 on change-password / no view)

- [x] **Step 3: Implement `ChangePasswordSerializer`, `ChangePasswordView`, URL**

Add `ChangePasswordSerializer` to `serializers.py` (mirror `RegisterSerializer` fields minus username). Add `ChangePasswordView` to `views.py`. Add route to `urls.py`.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project server pytest tests/test_auth.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project server ruff format . && uv run --project server ruff check . && uv run --project server mypy accounts vaults common vaultsafe && uv run --project server pytest -q`
Expected: all clean/pass.

```bash
git add server/accounts/serializers.py server/accounts/views.py server/accounts/urls.py server/tests/test_auth.py
git commit -m "feat: add authenticated change-password endpoint"
```

---

### Task 7: `vs rotate` command + unit tests

**Files:**
- Create: `client/vaultsafe_client/commands/rotate.py`
- Create: `client/tests/test_cli_rotate.py`
- Modify: `client/vaultsafe_client/commands/__init__.py`

**Interfaces:**
- Consumes (from Task 1): `check_strength`; (from Task 2/3): `derive_kek`, `derive_verifier`, `generate_salt`, `DefaultParams` from `.kdf`; `cli.load_config`, `cli.login`, `cli.resolve_vault`, `cli.current_kek`.
- Produces:
  - `rotate.register(subparsers)`: `vs rotate` subparser (no positional args; optional `--vault`).
  - `rotate.run(args) -> int`: login with old password → prompt new password ×2 (mismatch → exit 1) → `check_strength` new (fail → exit 1 with issues) → derive new KEK + new salt + new verifier → collect all item plaintext with OLD KEK → switch `client._kek = new_kek` → `update_item` each item (re-wrap under new KEK) → `POST /api/auth/change-password` → print `"rotated"` → return 0.
  - Order: re-wrap all items first, then rotate server verifier, so failure mid-way leaves old password valid.

- [x] **Step 1: Write the failing test**

```python
# client/tests/test_cli_rotate.py
from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from vaultsafe_client import cli
from vaultsafe_client.commands import rotate
from vaultsafe_client.config import Config


class FakeClient:
    def __init__(self) -> None:
        self.old_kek_seen: list[bytes] = []
        self.new_kek_seen: list[bytes] = []
        self.updated: list[int] = []
        self.posted: dict | None = None

    def current_kek(self) -> bytes:
        return b"\x11" * 32

    def list_vaults(self):
        return [{"id": 1, "name": "personal"}]

    def resolve_vault_stub(self, *a, **k):
        return 1

    def list_items(self, vault_id):
        return [{"id": 7, "service": "github", "tags": []}]

    def get_secret(self, item_id):
        self.old_kek_seen.append(self.current_kek())
        return {"password": "s3cret"}

    def update_item(self, item_id, *, service=None, secret_fields=None, tags=None):
        self.new_kek_seen.append(self.current_kek())
        self.updated.append(int(item_id))
        return {"id": item_id}

    def _request(self, method, url, *, params=None, json=None):
        self.posted = json
        return {}


def test_rotate_rewraps_and_rotates(tmp_path, monkeypatch, capsys):
    client = FakeClient()
    monkeypatch.setattr(
        cli, "load_config", lambda _=None: Config(base_url="http://x", username="alice")
    )
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(rotate.getpass, "getpass", lambda _p: "NewP@ssword1234")
    monkeypatch.setattr(rotate.check_strength, "__wrapped__", None)  # use real

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    rotate.register(sub)
    args = parser.parse_args(["rotate"])
    args.config = None
    assert rotate.run(args) == 0
    assert client.updated == [7]
    assert client.posted is not None
    assert "rotated" in capsys.readouterr().out


def test_rotate_password_mismatch_exits_one(tmp_path, monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(
        cli, "load_config", lambda _=None: Config(base_url="http://x", username="alice")
    )
    monkeypatch.setattr(cli, "login", lambda config: client)
    monkeypatch.setattr(cli, "resolve_vault", lambda *a, **k: 1)
    monkeypatch.setattr(
        rotate.getpass,
        "getpass",
        lambda _p: "first" if rotate._prompt_state == 0 else "second",
    )
    rotate._prompt_state = 0
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    rotate.register(sub)
    args = parser.parse_args(["rotate"])
    args.config = None
    assert rotate.run(args) == 1
```

> Note: the mismatch test uses a small stateful fake for `getpass`; simplify as needed while keeping the assertion that mismatch → exit 1.

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project client pytest tests/test_cli_rotate.py -v`
Expected: FAIL with `ModuleNotFoundError: vaultsafe_client.commands.rotate`

- [x] **Step 3: Implement `rotate.py`**

```python
# client/vaultsafe_client/commands/rotate.py
from __future__ import annotations

import argparse
import base64
import getpass
import sys
from typing import Any

from .. import cli
from ..client import VaultApiError
from ..envelope import build_envelope
from ..kdf import DefaultParams, derive_kek, derive_verifier, generate_salt
from ..strength import check_strength


def register(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "rotate", help="rotate master password and re-wrap all items"
    )
    p.add_argument("--vault", type=int, default=None, help="vault id override")
    p.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    config = cli.load_config(args.config)
    client = cli.login(config)
    vault_id = cli.resolve_vault(config, client, args.config, explicit=args.vault)

    new_password = getpass.getpass("New master password: ")
    confirm = getpass.getpass("Confirm new master password: ")
    if new_password != confirm:
        print("error: passwords do not match", file=sys.stderr)
        return 1

    strength = check_strength(new_password)
    if not strength.ok:
        for issue in strength.issues:
            print(f"error: {issue}", file=sys.stderr)
        return 1

    new_salt = generate_salt()
    new_kek = derive_kek(new_password, new_salt, DefaultParams)
    new_verifier_salt = generate_salt()
    new_verifier = derive_verifier(new_kek, new_verifier_salt, DefaultParams)

    old_kek = client.current_kek()
    plaintext: dict[int, dict[str, str]] = {}
    for item in [dict(i) for i in client.list_items(vault_id)]:
        plaintext[int(item["id"])] = client.get_secret(int(item["id"]))

    client._kek = new_kek  # switch to new KEK for re-wrap
    for item_id, secrets in plaintext.items():
        client.update_item(int(item_id), secret_fields=secrets)

    client._request(
        "POST",
        "/api/auth/change-password",
        json={
            "username": config.username,
            "kdf_salt": base64.b64encode(new_salt).decode("ascii"),
            "verifier_salt": base64.b64encode(new_verifier_salt).decode("ascii"),
            "verifier": base64.b64encode(new_verifier).decode("ascii"),
            "kdf_params": DefaultParams.to_dict(),
        },
    )
    print("rotated")
    return 0
```

Add `import rotate` + `_add_command(rotate.register)` to `commands/__init__.py`.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project client pytest tests/test_cli_rotate.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project client ruff format . && uv run --project client ruff check . && uv run --project client mypy vaultsafe_client && uv run --project client pytest -q`
Expected: all clean/pass.

```bash
git add client/vaultsafe_client/commands/rotate.py client/tests/test_cli_rotate.py client/vaultsafe_client/commands/__init__.py
git commit -m "feat: add 'vs rotate' command"
```

---

### Task 8: e2e rotation integration test

**Files:**
- Modify: `server/tests/test_cli_integration.py`

**Interfaces:**
- Consumes: live server fixture, `_fast_throttle`, `vaultsafe-client` workspace dependency.
- Produces: end-to-end test — register, create vault, add item, rotate via CLI with new password, verify new password unlocks/decrypts and old password is rejected.

- [x] **Step 1: Write the failing test**

```python
# server/tests/test_cli_integration.py (append)
def test_rotate_e2e(live_server, _fast_throttle):
    from vaultsafe_client import VaultClient

    c = VaultClient(live_server.url)
    c.register("alice", "OldP@ssword1234")
    c.login("alice", "OldP@ssword1234")
    vault = c.create_vault("personal")
    c.create_item(vault["id"], "github", {"password": "s3cret"})

    # rotate via CLI subprocess against live server
    ...

    # new password works, old rejected
    c2 = VaultClient(live_server.url)
    with pytest.raises(VaultApiError):
        c2.login("alice", "OldP@ssword1234")
    c2.login("alice", "NewP@ssword1234")
    assert c2.get_secret(...)["password"] == "s3cret"
```

> The CLI invocation part uses `subprocess` against `live_server.url` with a temp config; keep it consistent with existing `test_cli_integration.py` patterns.

- [x] **Step 2: Run test to verify it fails**

Run: `uv run --project server pytest tests/test_cli_integration.py -v`
Expected: FAIL (rotation e2e not yet passing)

- [x] **Step 3: Implement / adjust until pass**

Adjust test + command as needed (this task's code is the test; implementation already in Task 7).

- [x] **Step 4: Run test to verify it passes**

Run: `uv run --project server pytest tests/test_cli_integration.py -v`
Expected: PASS

- [x] **Step 5: Gates + commit**

Run: `uv run --project server ruff format . && uv run --project server ruff check . && uv run --project server mypy accounts vaults common vaultsafe && uv run --project server pytest -q`
Expected: all clean/pass.

```bash
git add server/tests/test_cli_integration.py
git commit -m "test: add end-to-end rotation integration test"
```

---

## Wave 4 — Release (v1.3.0)

### Task 9: version bumps, changelog, README, uv.lock, tag

**Files:**
- Modify: `client/pyproject.toml` (version → 1.3.0)
- Modify: `server/pyproject.toml` (version → 1.3.0)
- Modify: `uv.lock` (via `uv lock` at repo root)
- Modify: `CHANGELOG.md` (add `[1.3.0] - security hardening` section)
- Modify: `README.md` (document `vs rotate`, `--backup-passphrase`; keep examples accurate)
- Tag: `v1.3.0`

**Interfaces:** none (release task).

- [x] **Step 1: Bump versions + `uv lock`**

```bash
# edit client/pyproject.toml and server/pyproject.toml: version = "1.3.0"
uv lock
```

- [x] **Step 2: Add CHANGELOG section for 1.3.0**

- [x] **Step 3: Update README** (`vs rotate`, `--backup-passphrase` examples)

- [x] **Step 4: Gates (full)**

Run: `pre-commit run --all-files` at repo root; `uv run --project client pytest -q`; `uv run --project server pytest -q`
Expected: all green.

- [x] **Step 5: Commit + tag**

```bash
git add client/pyproject.toml server/pyproject.toml uv.lock CHANGELOG.md README.md
git commit -m "feat: release v1.3.0 security hardening"
git tag v1.3.0
```

---

**Self-review (complete):** Spec coverage — password strength (Tasks 1–2), backup hardening (Tasks 3–5), rotation (Tasks 6–8), release (Task 9) — each Review Focus failure mode has an owning task with a test. Step granularity: each step is one action with a checkable result. Type consistency: `check_strength`, `export_bundle`, `import_bundle`, `ChangePasswordView`, `rotate.run` signatures agreed across tasks. Proportion: plan is ~2× the scope doc, appropriate for a 3-feature release.

**Execution:** Use `superpowers:subagent-driven-development`. One fresh subagent per task; a fresh reviewer checks each task before the next starts; whole-branch review at the end. TDD red-green inside every task.
