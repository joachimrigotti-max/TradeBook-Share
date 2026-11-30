from __future__ import annotations

from performance.module_contract import ModuleRegistry
from performance.modules.abc_game_map import ABCGameMapModule
from performance.modules.go_nogo_test import GoNoGoModule
from performance.modules.psych_modules import build_psych_modules

_REGISTERED = False


def register_builtin_modules() -> None:
    global _REGISTERED
    if _REGISTERED:
        return

    ModuleRegistry.register(GoNoGoModule())
    ModuleRegistry.register(ABCGameMapModule())
    for mod in build_psych_modules():
        ModuleRegistry.register(mod)

    _REGISTERED = True
