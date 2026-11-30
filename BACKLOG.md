# Backlog

Work that has been identified but not yet scheduled. Pick an item, break it into a plan, and update this file when shipped.

## Verification pass

- [x] Re-run the full gate suite after the final docs commit `38b4456` (docs sync) and confirm everything is green end-to-end:
  - pre-commit run --all-files at repo root
  - client: ruff format/check, mypy, pytest
  - server: ruff format/check, mypy, pytest

## SDD wrap-up

- [x] Mark `docs/superpowers/plans/2026-09-10-vaultsafe-cli.md` as shipped (status line/heading noting v1.2.0 + shipped).
- [x] Confirm `.superpowers/sdd/progress.md` ledger is final (A1–B4 + FINAL rows already recorded).

## New milestone candidates

Ideas for a future release (scope and pick before planning). Refined scope for v1.3.0 is documented in
`docs/superpowers/plans/2026-11-30-vaultsafe-v130-scope.md`. Items are left unchecked — not implemented yet.

- [ ] Vault key rotation / `vs rotate` command — SCOPED for v1.3.0: master-password rotation only (new KEK + new salt, re-wrap every DEK across all vaults/items, new authenticated `POST /api/auth/change-password` server endpoint). Envelope version stays 1. Out of scope: per-item DEK rotation without a password change, key versioning, multi-device re-wrap, rollback on interrupted rotation.
- [ ] Backup encryption hardening — SCOPED for v1.3.0: optional separate backup passphrase (Argon2id-derived backup KEK, random salt + `DOC_VERSION → 2` in the backup header) for `vs export`/`vs import`; account-KEK behavior preserved as the default and remains importable (backward compatible). Pure client change; no server changes.
- [ ] Server TLS for remote vault access — DEFERRED to v1.4.0: TLS is deployment/ops (cert issuance, reverse proxy, `runserver --certificate`); httpx already supports `https://` base URLs and Django dev server supports TLS flags. Handle as a docs-only production-checklist item now.
- [ ] Other v1.3.0 ideas — client-side password strength policy (INCLUDE v1.3.0, small stdlib checker wired into register/add/rotate); OS keyring KEK caching (DEFER to v1.4.0, requires a `keyring` dependency decision).

## Housekeeping

- [x] README / CHANGELOG polish and any remaining repo hygiene.