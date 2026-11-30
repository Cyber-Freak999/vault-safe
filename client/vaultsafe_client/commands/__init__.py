# client/vaultsafe_client/commands/__init__.py
from __future__ import annotations

from typing import Any

from . import add, export_cmd, gen, get, import_cmd, init, ls, rm, rotate, unlock

_COMMAND_REGISTERS: list[Any] = []


def register_all(subparsers: Any) -> None:
    for register in _COMMAND_REGISTERS:
        register(subparsers)


def _add_command(register: Any) -> None:
    _COMMAND_REGISTERS.append(register)


_add_command(add.register)
_add_command(export_cmd.register)
_add_command(gen.register)
_add_command(get.register)
_add_command(import_cmd.register)
_add_command(init.register)
_add_command(ls.register)
_add_command(rm.register)
_add_command(rotate.register)
_add_command(unlock.register)
