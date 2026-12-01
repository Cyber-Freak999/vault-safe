# Rotation Encapsulation Design

**Status:** approved in conversation on 2026-12-01

## Intent

Address the two judgement-call smells found in the v1.3.0 review: `vs rotate` assigns `VaultClient._kek` directly, and the password-strength rejection shape is repeated across the API and CLI surfaces. The goal is to keep the rotation invariant with the state it protects, without changing rotation behaviour or adding new dependencies.

## Goals

- No code outside `VaultClient` reads or writes `_kek`.
- Rotation snapshots plaintext under the old KEK, re-wraps every item under the new KEK, then changes the server verifier; any failure restores the old KEK and re-wraps.
- CLI commands share one place for turning a failed strength check into `error: <issue>` lines on stderr.
- Existing success, rollback, and manual-recovery behaviour is preserved.

## Non-goals

- No server changes, envelope format changes, or new dependencies.
- No change to `VaultClient.register`, which keeps raising `VaultApiError("weak_password", ...)`.
- No consolidation of the duplicated confirm-password prompt in `add.py` and `rotate.py`.
- No generic key-rotation framework, key versioning, or per-item DEK rotation.

## Constraints

- Python 3.13; `uv` workspace; ruff format/check, mypy, and pytest must stay green for `client/`.
- CLI returns 0 on success and 1 on failure; user-facing errors go to stderr prefixed with `error: `.
- `vs rotate` must keep the prompt order: new password, confirmation, then strength check.
- Rotation must work with zero vaults or zero items.

## Approaches considered

1. **Client owns rotation (chosen).** Add `VaultClient.rotate_master_password(new_password, *, params=DefaultParams)` plus `RotationError`. The command supplies prompts and messages; the client owns the KEK swap and rollback. This removes private access entirely and puts recovery next to the state it protects. Cost: transaction tests move from a CLI fake to client-level `httpx.MockTransport` tests.
2. **KEK-scoped context manager.** `with client.using_kek(new_kek): ...` keeps command orchestration but still exposes the concept of a KEK swap to the CLI; it reduces the smell rather than removing it.
3. **Separate `KeyRotation` service.** Clean boundary but a new module and indirection for one command — speculative generality here.

A public `set_kek()` setter was rejected: it would hide the private access without moving the rollback invariant.

## Design

In `client/vaultsafe_client/client.py`:

```python
class RotationError(Exception):
    def __init__(self, message: str, *, rollback_failed: bool) -> None: ...

def rotate_master_password(
    self, new_password: str, *, params: KdfParams = DefaultParams
) -> None: ...
```

The method:

1. captures `old_kek = self._require_unlocked()`;
2. generates `kdf_salt` and `verifier_salt`, derives `new_kek` and `verifier`;
3. reads every item's plaintext with `get_secret` while `_kek` is still the old one;
4. sets `self._kek = new_kek`, re-wraps every item with `update_item`, then calls `change_password(...)`;
5. on any exception, restores `old_kek`, re-wraps all items, and raises `RotationError` with `rollback_failed` set when any rollback write failed.

On success the client remains unlocked with the new KEK, matching the server verifier.

In `client/vaultsafe_client/cli.py`:

```python
def require_strong_password(password: str, username: str) -> bool: ...
```

prints one `error: <issue>` line per failed rule and returns `result.ok`. `commands/add.py` and `commands/rotate.py` call it; `VaultClient.register` is unchanged.

In `commands/rotate.py`, the transaction block becomes one call to `client.rotate_master_password(new_password)` wrapped in a `RotationError` handler that prints the error to stderr and returns 1.

## Testing seams

- **Client HTTP seam:** `VaultClient` with `httpx.MockTransport`, as used in `client/tests/test_client.py`. Catches KEK use on the wire and rollback ordering; misses CLI messaging.
- **CLI seam:** command `run(args)` with `cli.login` monkeypatched to a small stub. Catches prompts, delegation, messages, and exit codes; misses crypto/wire behaviour.

## Verification

Run from `client/`: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy vaultsafe_client`, `uv run pytest -q`.
