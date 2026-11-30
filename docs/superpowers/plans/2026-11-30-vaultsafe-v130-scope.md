# VaultSafe v1.3.0 scope proposal

**Date:** 2026-11-30
**Status:** Proposed (scope refinement only — no implementation)
**Milestone:** v1.3.0 (follows shipped v1.2.0 encrypted backup)
**Author:** OpenCode subagent (scoping)

## Purpose

Refine the four "New milestone candidates" in `BACKLOG.md` into a concrete, bounded scope for v1.3.0. This document decides what goes in, what gets deferred, and why. It does **not** implement anything; no source under `client/` or `server/` is touched here.

## Current state

- Shipped: `v1.1.0` (CLI core: `init/unlock/add/get/ls/rm/gen`) and `v1.2.0` (encrypted `vs export`/`vs import` backup sealed under the account KEK).
- Both `client/pyproject.toml` and `server/pyproject.toml` are at `version = "1.2.0"`.
- The design spec (`docs/superpowers/specs/2026-09-08-vaultsafe-design.md`) explicitly defers: TOTP 2FA, encrypted backup export/import (now shipped as v1.2.0), key/password rotation, OS keyring KEK caching, multi-device sync, and remote hosting.
- The CLI plan (`docs/superpowers/plans/2026-09-10-vaultsafe-cli.md`) covers v1.1.0/v1.2.0 only; v1.3.0 is not pre-planned.

## Decision summary

| Candidate | v1.3.0 decision | Rationale |
|---|---|---|
| Backup encryption hardening | **Include** | Small, pure-client, additive, builds directly on v1.2.0 export/import. High user value for long-lived/off-site backups. |
| Key rotation / `vs rotate` | **Include (scoped)** | Explicitly deferred in the design spec; a core password-manager security feature. Scoped to master-password rotation + full DEK re-wrap via one new authenticated server endpoint. Largest ticket in the milestone. |
| Server TLS for remote vault access | **Defer to v1.4.0** | Primarily deployment/ops (cert issuance, reverse proxy, `runserver --certificate`). httpx already supports `https://` base URLs; Django dev server supports TLS flags. Real work is cert management + deployment docs, not app code. Handle as a docs/production-checklist item now. |
| Other ideas | **Mixed** | Client-side password strength policy → **include** (small, stdlib, design spec says enforced client-side). OS keyring KEK caching → **defer to v1.4.0** (requires a `keyring` dependency decision; not essential). |

**Theme:** v1.3.0 = "security hardening" (backup hardening, key rotation, password strength).

---

## 1. Backup encryption hardening — INCLUDE

### What it is

Today `vs export` seals the backup bundle under the account KEK (derived from the master password). Anyone who knows the master password can decrypt any backup, and rotating the master password does **not** re-encrypt historical backups.

Hardening adds an **optional separate backup passphrase**: export derives a backup-specific KEK via Argon2id from a backup passphrase (random salt stored in the backup header) and seals under it; import requires the same passphrase. When no backup passphrase is supplied, the existing account-KEK behavior is preserved unchanged (backward compatible read of v1 backups and new v1-style backups). The backup format header gains `backup_kdf_salt`, `backup_kdf_params`, and `backup_version`; `DOC_VERSION` bumps from 1 → 2.

### Why it matters

Backups are long-lived and often moved off-site / into cloud storage, frequently outliving a master-password rotation. A separate passphrase means a rotated master password does not retroactively expose old backups, and a backup can be restored without knowing the current account password.

### Files to touch (client only — no server changes)

- `client/vaultsafe_client/export.py` — add optional `backup_passphrase` sealing/unsealing (reuse `kdf.derive_kek`), new header fields, `DOC_VERSION = 2`, import reads the passphrase path; keep v1 account-KEK import working.
- `client/vaultsafe_client/commands/export_cmd.py` — add `--passphrase` flag + `getpass` prompt.
- `client/vaultsafe_client/commands/import_cmd.py` — add `--passphrase` flag + `getpass` prompt.
- `client/tests/test_export.py` — round trip with/without passphrase, wrong passphrase rejected, tampered rejected, version rejection, backward compat with account-KEK v1 backups.
- `server/tests/test_cli_integration.py` — extend export/import e2e with a passphrase.
- `client/pyproject.toml` / `server/pyproject.toml` / `uv.lock` — version → `1.3.0`.
- `CHANGELOG.md`, `README.md` (CLI section).

### Public API / CLI surface added

- `export_bundle(bundle, kek, *, backup_passphrase: str | None = None) -> bytes`
- `import_bundle(data, kek, *, backup_passphrase: str | None = None) -> Bundle`
- `vs export [path] [--passphrase]`
- `vs import <path> [--passphrase]`
- Backup header format v2 (`format`/`version`/`backup_version`/`backup_kdf_salt`/`backup_kdf_params`/`created`/`vault_name`/`envelope`).

### Breaking changes

None to the envelope format. `DOC_VERSION` 2 backups are a new format; v1 (account-KEK) backups remain importable. No server changes, no API changes.

### Tests to add

- Unit: round trip (with & without passphrase), wrong passphrase → `ExportError`, tampered ciphertext → `ExportError`, garbage/malformed header → `ExportError`, v1 account-KEK backward-compat import, `DOC_VERSION` rejection of unknown future versions.
- Integration: live-server `vs export --passphrase` → `vs import --passphrase` → `vs get` round trip.

### Feasible for v1.3.0?

**Yes.** Pure client, ~1 module plus two small command edits, additive and backward compatible. Estimated small.

---

## 2. Key rotation / `vs rotate` — INCLUDE (scoped)

### What it is

Change the master password. The client derives a new KEK from the new password + a new salt, re-derives the verifier, re-wraps **every DEK** across all vaults/items (fetch → unseal with old KEK → seal with new KEK → PATCH each item), and updates the server-stored verifier/salts/params via a new authenticated endpoint. The envelope format (version 1) does **not** change; only the wrapping key changes.

### Why it matters

Password rotation is a core password-manager security feature and is explicitly deferred in the design spec ("key/password rotation"). A compromised or weak master password must be rotatable without recreating the vault.

### Scope boundary (what is IN and OUT)

- IN: change master password; new KEK + new salt; new verifier; full re-wrap of every item's DEK; one new authenticated server endpoint to update the profile; `vs rotate` CLI command.
- OUT: per-item DEK rotation without a password change; key versioning / multiple envelope versions; re-wrapping metadata (`service`/`tags` stay plaintext); multi-device re-wrap; automatic rotation schedules.

### Files to touch

**Server (one new authenticated endpoint):**
- `server/accounts/` — new view/endpoint `POST /api/auth/change-password` (Bearer-token authenticated) accepting `{verifier, verifier_salt, kdf_salt, kdf_params}` (all derived client-side from the new password; the server never sees the password) and updates `VaultUserProfile`. URL routing + serializer. No model changes (existing `kdf_salt`, `verifier_salt`, `verifier`, `kdf_params` fields are reused).
- `server/tests/` — unit tests for the change-password endpoint (wrong current session rejected, profile updated, verifier rejected on next login with old password).
- `server/tests/test_cli_integration.py` — extend with e2e `vs rotate` flow (rotate password, then `vs get` with new password works, old password fails).

**Client:**
- `client/vaultsafe_client/client.py` — add a method to send the new verifier params to `/api/auth/change-password` (reuse the existing request/error machinery; no crypto changes — reuse `kdf` and `envelope`).
- `client/vaultsafe_client/commands/rotate.py` — new `vs rotate` command: confirm current unlock, prompt new password + confirm, iterate all vaults/items, unseal + re-seal every DEK, PATCH each item, then call change-password on the server.
- `client/vaultsafe_client/commands/__init__.py` — register `rotate`.
- `client/tests/test_cli_rotate.py` — unit tests for the command (rehappy path, wrong confirm aborts, server error surfaces).

**Release:**
- `client/pyproject.toml` / `server/pyproject.toml` / `uv.lock` — version → `1.3.0`.
- `CHANGELOG.md`, `README.md` (CLI section).

### Public API / CLI surface added

- `POST /api/auth/change-password` (server, authenticated)
- `VaultClient.change_password(...)` (client)
- `vs rotate` command

### Breaking changes

None to the envelope format. New server endpoint (additive). Rotation rewrites every item's envelope in place (data rewrite) — per-item PATCH is atomic, but an interrupted rotation can leave some items wrapped under the new KEK and some under the old; undecryptable items must be re-rotated. Documented limitation, not a blocker.

### Tests to add

- Server: change-password endpoint unit tests (auth required, profile updated, old verifier invalidated, new verifier accepted on login).
- Client: `vs rotate` command unit tests (rehappy path, mismatched confirm aborts before any writes, API error → exit 1).
- Integration: e2e rotate → `get` with new password succeeds, `get` with old password fails.

### Feasible for v1.3.0?

**Yes, but it is the largest ticket.** It spans client + server and requires a new endpoint. Scoped tightly (password rotation only). Flag as the scope risk: if the server-endpoint work slips, rotation is the first candidate to move to v1.4.0 without affecting backup hardening or password strength.

---

## 3. Server TLS for remote vault access — DEFER to v1.4.0

### What it is

Serve the VaultSafe API over HTTPS (TLS) so the vault can be reached safely from other devices / over a network.

### Why it matters

The design spec states: "Transport must run over TLS in any non-localhost deployment." Verifier-based login is vulnerable to network interception without TLS, and the documented limitation explicitly calls out transport TLS as a production requirement.

### Why defer

TLS is primarily a **deployment/ops concern**, not application code:
- `httpx` already supports `https://` base URLs in the client; no client code change is required to talk to a TLS server.
- Django's `runserver` supports `--certificate`/`--key-file` for local TLS.
- Production packaging (gunicorn behind a reverse proxy with a managed cert) is configuration-only per the design spec ("a move to gunicorn/Postgres/containers is configuration-only, never a redesign").

The real work is cert issuance/renewal, reverse-proxy config, and deployment documentation — out of scope for a code milestone.

### Recommended handling now

- Add TLS to the production checklist / self-hosting docs (docs-only): require HTTPS for any non-localhost deployment, suggest `runserver --certificate/--key-file` locally and a reverse proxy + managed cert in production.
- Optionally add a client `verify`/CA-bundle toggle later if self-signed certs become common.

**Decision:** defer the "Server TLS" candidate to v1.4.0; no source changes for v1.3.0.

---

## 4. Other v1.3.0 ideas

Two concrete, grounded suggestions from the design spec's deferred list.

### 4a. Client-side password strength policy — INCLUDE (small)

The design spec says password strength rules are "enforced client-side (documented in the client)" but nothing is implemented. Add a small stdlib-only strength checker (minimum length, character-class diversity, optional common-password deny list) applied at `register`, `add --ask`, and `rotate`.

- Files: new `client/vaultsafe_client/password_strength.py` + `client/tests/test_password_strength.py`; wire into `client.py.register`/`login`-adjacent paths and the `add`/`rotate` commands.
- Rationale: tiny, client-only, zero new dependencies, directly implements a deferred design-spec item, improves security of the new `vs rotate` flow.
- No breaking changes; additive validation.

### 4b. OS keyring KEK caching — DEFER to v1.4.0

The design spec defers "OS keyring integration for caching the KEK at rest." Currently `vs` prompts for the master password on every command (no KEK or token is persisted). Caching the KEK in the OS keyring (Windows Credential Manager, macOS Keychain, Linux Secret Service) after `vs unlock` would let subsequent commands run without reprompting.

- Rationale: high daily-use value for the CLI, explicitly deferred in the design spec.
- Why defer: requires a new dependency (`keyring`) or stdlib `ctypes` bindings, plus a clear security boundary (KEK never written to plaintext disk). That dependency decision and the keyring abstraction deserve their own milestone; not essential for v1.3.0.

---

## Recommended v1.3.0 scope (final)

**Include:**
1. Backup encryption hardening (optional backup passphrase, `DOC_VERSION → 2`, backward compatible).
2. Key rotation / `vs rotate` (master-password rotation + full DEK re-wrap + new `/api/auth/change-password` endpoint).
3. Client-side password strength policy (small stdlib checker wired into register/add/rotate).

**Defer:**
- Server TLS → v1.4.0 (deployment/ops; docs-only production checklist now).
- OS keyring KEK caching → v1.4.0 (new `keyring` dependency decision).
- TOTP 2FA, multi-device sync, remote hosting → remain deferred per the design spec (out of v1.3.0).

## Suggested task list

The tasks below are independent enough to be split into waves (client-only tasks in parallel; server endpoint and `rotate` command depend on each other).

**Wave 1 — password strength (client, stdlib, parallel)**
- [ ] Create `client/vaultsafe_client/password_strength.py` + unit tests.
- [ ] Wire strength check into `client.py.register` (and document for `add`/`rotate` callers).
- [ ] Client gates + commit.

**Wave 2 — backup encryption hardening (client, parallel with wave 1)**
- [ ] Extend `client/vaultsafe_client/export.py` with optional `backup_passphrase` sealing/unsealing, `DOC_VERSION = 2`, new header fields; keep v1 account-KEK import.
- [ ] Add `--passphrase` to `export_cmd.py` and `import_cmd.py`.
- [ ] Unit tests in `client/tests/test_export.py`; extend `server/tests/test_cli_integration.py`.
- [ ] Client + server gates + commit.

**Wave 3 — key rotation server endpoint (server)**
- [ ] Add `POST /api/auth/change-password` endpoint + routing + serializer (update `VaultUserProfile`).
- [ ] Server unit tests + gates + commit.

**Wave 4 — `vs rotate` command (client, depends on wave 3 endpoint shape)**
- [ ] Add `VaultClient.change_password(...)` in `client.py`.
- [ ] Create `client/vaultsafe_client/commands/rotate.py` + register in `commands/__init__.py`.
- [ ] Unit tests `client/tests/test_cli_rotate.py`; extend integration e2e in `server/tests/test_cli_integration.py`.
- [ ] Client + server gates + commit.

**Wave 5 — release (depends on waves 1–4)**
- [ ] Bump `client/pyproject.toml` / `server/pyproject.toml` → `1.3.0`; `uv lock`.
- [ ] `CHANGELOG.md` entry; `README.md` CLI section updates.
- [ ] Production checklist TLS note (docs-only).
- [ ] Full gate suite (`pre-commit run --all-files`, client pytest, server pytest, mypy both).
- [ ] Commit + tag `v1.3.0`.

## Risks / open decisions

- Rotation atomicity: an interrupted rotation leaves a mix of old-/new-KEK-wrapped items. Mitigate by documenting the risk and requiring the user to complete rotation; no rollback mechanism in v1.3.0 scope.
- `keyring` dependency: if OS keyring caching is later pulled into v1.3.0, the "no new client dependencies" convention from the CLI plan must be revisited.
- TLS: deferring means no code enforces HTTPS in v1.3.0; the production-checklist doc is the only guardrail until v1.4.0.

## Relation to source constraints

This proposal touches **no source under `client/` or `server/`**. The only repo changes associated with this scoping are this proposal document and the refined scope text in `BACKLOG.md` (under "New milestone candidates"). Items are left unchecked — they are not implemented.
