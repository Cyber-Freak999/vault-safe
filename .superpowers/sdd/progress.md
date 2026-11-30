# SDD Progress Ledger — VaultSafe CLI (`vs`)

Milestone: daily-use `vs` CLI — CLI core (v1.1.0) and encrypted backup (v1.2.0). Both milestones shipped; tags `v1.1.0` and `v1.2.0`.

| Task | Scope | Status | Summary |
|------|-------|--------|---------|
| A1 | `config.py` + unit tests | DONE / shipped | Config dataclass, XDG config discovery, TOML load/save with validation |
| A2 | `generator.py` + unit tests | DONE / shipped | `generate_password()` crypto-random with all char classes, length 8..128 |
| A3 | `clipboard.py` + unit tests | DONE / shipped | `copy_to_clipboard()` via wl-copy/xclip/pbcopy, `None` fallback |
| A4 | `cli.py`, `cli_main.py`, `commands/__init__.py` shell, `client.py` `health()`/`current_kek()` | DONE / shipped | Shared CLI helpers (`load_config`, `login`, `resolve_vault`, `find_items`), `vs` entry point, skeleton registry |
| A5 | `commands/init.py` + test | DONE / shipped | `vs init` writes config and pings `/api/health` |
| A6 | `commands/unlock.py` + test | DONE / shipped | `vs unlock` verifies the master password |
| A7 | `commands/add.py` + test | DONE / shipped | `vs add` generates/stores an item, copies password to clipboard |
| A8 | `commands/get.py` + test | DONE / shipped | `vs get` retrieves/copies a single item; errors on zero/multiple matches |
| A9 | `commands/ls.py` + test | DONE / shipped | `vs ls` lists stored services with tags, query/tag filters |
| A10 | `commands/rm.py` + test | DONE / shipped | `vs rm` deletes an item with `-y`/confirmation prompt |
| A11 | `commands/gen.py` + test | DONE / shipped | `vs gen` prints a random password (default length 20) |
| A12 | Registry wiring + live-server integration tests + v1.1.0 bump/tag/changelog | DONE / shipped | All seven commands wired; e2e CLI tests green; v1.1.0 released |
| B1 | `export.py` + unit tests | DONE / shipped | Encrypted backup bundle builder/seal/unseal (`ExportError`) under the account KEK |
| B2 | `commands/export_cmd.py` + test | DONE / shipped | `vs export` writes an encrypted, self-describing JSON backup file |
| B3 | `commands/import_cmd.py` + test | DONE / shipped | `vs import` restores/migrates items from a backup (create/update/skip) |
| B4 | Registry wiring + backup e2e test + v1.2.0 bump/tag/changelog/README | DONE / shipped | export/import wired; export→import round trip green; v1.2.0 released |
| FINAL | Milestone close | COMPLETE | CLI milestone complete: v1.1.0 + v1.2.0 shipped, all gates green |
