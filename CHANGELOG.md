# Changelog

All notable changes follow Conventional Commits.

## [1.3.0] - security hardening

### Added

- Client-side password strength policy (length, character variety, username match, trivial/repeat checks) enforced before KEK derivation/network calls; wired into registration, `vs add --ask`, and `vs rotate`.
- `vs export --backup-passphrase` / `vs import --backup-passphrase`: optional backup passphrase derives a separate Argon2id backup KEK (DOC_VERSION 2, backward compatible with v1 account-KEK bundles).
- `POST /api/auth/change-password` authenticated endpoint for verifier/KDF rotation, with bounded KDF-parameter validation and an audit entry.
- `vs rotate`: master-password rotation that re-wraps every item envelope across all vaults under a new KEK, then rotates the server verifier. Failed rotations restore the old KEK; the old password remains valid until verifier rotation completes.

### Fixed

- Corrupt backup headers and wrong backup passphrases now produce clear `error:` messages instead of tracebacks; backup KEK and salt must be supplied together.

## [1.2.0] - encrypted backup

### Added

- `vs export` / `vs import`: encrypted, self-describing JSON backups sealed under the account KEK (no separate backup password).

## [1.1.0] - CLI

### Added

- `vs` CLI with `init`, `unlock`, `add`, `get`, `ls`, `rm`, `gen` subcommands; config at `~/.config/vaultsafe/config.toml`; `vs` console script in `vaultsafe-client`.
- Live-server end-to-end CLI integration tests.

## [1.0.0] - core complete
- Full zero-knowledge core verified: client crypto, accounts, vaults, audit, docs.

## [0.4.0] - hardening & docs
- OpenAPI schema + Swagger UI, end-to-end integration tests, throttle coverage, README.

## [0.3.0] - vaults
- Vault and item CRUD, service/tag search, server-side envelope validation, audit log.

## [0.2.0] - accounts
- Zero-knowledge register, preauth, login/logout/me, token auth, brute-force lockout.

## [0.1.0] - client crypto core
- Argon2id KEK/verifier derivation, AES-256-GCM envelope, HTTP client.