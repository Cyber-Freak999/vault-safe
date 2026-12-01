# Rotation Encapsulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move master-password rotation inside `VaultClient` and share the CLI strength-check reporting, removing private `_kek` access from commands.

**Architecture:** `VaultClient.rotate_master_password` owns the KEK swap, item re-wrap, verifier change, and rollback, raising a typed `RotationError`. Commands keep only interaction and messaging; `cli.require_strong_password` centralizes CLI strength feedback.

**Tech Stack:** Python 3.13, httpx, pytest, ruff, mypy, uv.

**Spec:** `docs/superpowers/specs/2026-12-01-rotation-encapsulation-design.md`

## Global Constraints

- No new dependencies; no server-side changes; envelope version stays 1.
- Commands must never read or write `VaultClient._kek`.
- CLI returns 0 on success, 1 on failure; user-facing errors go to stderr with the exact prefix `error: `.
- Rotation reads all plaintext before changing `_kek`, re-wraps every item, then calls `change_password`; any failure restores the old KEK and re-wraps all items.
- Rotation works with zero vaults or zero items.
- `VaultClient.register` keeps raising `VaultApiError("weak_password", ...)` with its current message.
- `client/` gates must pass: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy vaultsafe_client`, `uv run pytest -q`.

## Review Focus

- **Locked client:** calling rotation before login must raise `VaultApiError("not_unlocked")` with no HTTP writes — pinned in Task 1.
- **No vaults or items:** rotation must still change the verifier and succeed — pinned in Task 1.
- **Verifier update failure after re-wrap:** old KEK restored, every item still decrypts, and no rollback failure reported — pinned in Task 1.
- **Rollback write failure:** `RotationError.rollback_failed` is True and the CLI prints the manual-recovery message rather than "restored old password" — pinned in Tasks 1 and 2.
- **Weak password through `vs add --ask` and `vs rotate`:** every issue is printed as a separate `error: ` line and nothing is written — pinned in Task 2.

---

### Task 1: Client-owned rotation

**Files:**
- Modify: `client/vaultsafe_client/client.py`
- Test: `client/tests/test_client.py`

**Interfaces:**
- Consumes: existing `VaultClient.login`, `get_secret`, `list_vaults`, `list_items`, `update_item`, `change_password`, `_require_unlocked`; `KdfParams`, `DefaultParams`, `derive_kek`, `derive_verifier`, `generate_salt`.
- Produces: `RotationError(Exception)` with `.rollback_failed: bool`; `VaultClient.rotate_master_password(new_password: str, *, params: KdfParams = DefaultParams) -> None`. Task 2 consumes both.

- [ ] **Step 1: Write failing tests at the client HTTP seam**

Add to `client/tests/test_client.py` using its existing `httpx.MockTransport` helper. Use `FAST` KDF params and assert through public behaviour (`get_secret`, request payloads), not through `_kek`, except where asserting restoration is unavoidable. Work one test at a time: write it, run it red, then move on.

Tests to add:

1. `test_rotate_master_password_rewraps_and_changes_verifier`: mock preauth/login plus two vaults with one item each; rotate with a new password; assert every PATCH envelope decrypts under `derive_kek(new_password, kdf_salt_from_change_password_request, FAST)`, `get_secret` still returns plaintext after rotation, and the change-password payload has `kdf_params == FAST.to_dict()`.
2. `test_rotate_with_no_items_still_changes_verifier`: empty vault list; assert rotation succeeds and one change-password request is made.
3. `test_rotate_verifier_failure_restores_old_kek`: fail the change-password request; assert `RotationError.rollback_failed is False`, all items were re-written with the old KEK, and `get_secret` still decrypts.
4. `test_rotate_rollback_failure_is_reported`: fail change-password and one rollback PATCH; assert `RotationError.rollback_failed is True`.
5. `test_rotate_before_login_raises_not_unlocked`: no login; assert `VaultApiError.code == "not_unlocked"` and no requests were made.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd client && uv run pytest tests/test_client.py -q`
Expected: FAIL with `AttributeError` for the missing method (or `ImportError` for the missing error class).

- [ ] **Step 3: Implement the client operation**

In `client/vaultsafe_client/client.py`, define `RotationError` with a `message` and keyword-only `rollback_failed`, and `VaultClient.rotate_master_password` with the signature above. Follow the five-step sequence in the spec. Reuse existing client methods; do not add a second crypto implementation. When a failure occurs, attempt every rollback item even if one fails, and raise `RotationError` from the original exception.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd client && uv run pytest tests/test_client.py -q`
Expected: PASS, all tests in the file green.

- [ ] **Step 5: Commit**

```bash
git add client/vaultsafe_client/client.py client/tests/test_client.py
git commit -m "feat: move password rotation into VaultClient"
```

### Task 2: CLI strength helper and rotation command

**Files:**
- Modify: `client/vaultsafe_client/cli.py`
- Modify: `client/vaultsafe_client/commands/add.py`
- Modify: `client/vaultsafe_client/commands/rotate.py`
- Create: `client/tests/test_cli_helpers.py`
- Modify: `client/tests/test_cli_rotate.py`

**Interfaces:**
- Consumes: `RotationError` and `VaultClient.rotate_master_password` from Task 1; `check_strength` / `StrengthResult` from `vaultsafe_client.strength`.
- Produces: `cli.require_strong_password(password: str, username: str) -> bool`, which prints issues to stderr and returns `StrengthResult.ok`.

- [ ] **Step 1: Write failing tests at the CLI seam**

Work one red-green slice at a time.

1. In `client/tests/test_cli_helpers.py`, add `test_require_strong_password_reports_each_issue`: a weak password produces one `error: ` stderr line per issue and the function returns False; a strong password with a different username returns True and prints nothing.
2. In `client/tests/test_cli_add.py`, keep `test_run_ask_rejects_weak_password` as-is; it must continue to pass after `add.py` switches to the helper.
3. Replace the transaction-specific `FakeClient` in `client/tests/test_cli_rotate.py` with a stub exposing only `rotate_master_password`. Keep the existing cases for vault override, password mismatch, weak password, success printing `rotated`, and rotation error printing:
   - a `RotationError("error: rotation failed; restored old password", rollback_failed=False)` yields exit 1 and that message on stderr;
   - a `RotationError("error: rollback failed after rotation error; some items may require re-rotation", rollback_failed=True)` yields exit 1 and the manual-recovery message, not the "restored old password" message.
   Remove the old assertions that mutate or inspect `client._kek`; transaction behaviour is covered by Task 1.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd client && uv run pytest tests/test_cli_helpers.py tests/test_cli_add.py tests/test_cli_rotate.py -q`
Expected: FAIL for the missing helper and for the rotate stub's missing delegation.

- [ ] **Step 3: Implement the CLI changes**

Add `require_strong_password` to `client/vaultsafe_client/cli.py`, importing `sys` and `check_strength`. It prints `f"error: {issue}"` to `sys.stderr` for each issue and returns the result's `ok` value. Replace the strength-check blocks in `commands/add.py` and `commands/rotate.py` with calls to it. Replace the transaction block in `commands/rotate.py` with one `client.rotate_master_password(new_password)` call and a `RotationError` handler that prints `str(exc)` to stderr and returns 1; keep the final `print("rotated")` and `return 0`.

- [ ] **Step 4: Run the tests and the full client gate**

Run: `cd client && uv run pytest -q`
Expected: PASS, all client tests green.

Run: `cd client && uv run ruff format --check . && uv run ruff check . && uv run mypy vaultsafe_client`
Expected: all commands exit 0 with no findings.

- [ ] **Step 5: Commit**

```bash
git add client/vaultsafe_client/cli.py client/vaultsafe_client/commands/add.py client/vaultsafe_client/commands/rotate.py client/tests/test_cli_helpers.py client/tests/test_cli_add.py client/tests/test_cli_rotate.py
git commit -m "refactor: share CLI strength reporting and use client rotation"
```
