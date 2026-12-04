"""Feed zKillboard (R2Z2): cliente, modelos, repositório e processador.

Importação preguiçosa como em `logs`/`sde`/`map`/`intel`: `models` não depende
de banco e entra eager; `client`/`processor` só são importados quando usados
(o cliente importa `httpx` sob demanda).
"""

from .models import (
    Attacker,
    Killmail,
    KillmailParseError,
    Victim,
    ZKillCursor,
    cursor_from_row,
    parse_killmail,
    parse_package,
)

__all__ = [
    "Attacker",
    "Killmail",
    "KillmailParseError",
    "Victim",
    "ZKillCursor",
    "cursor_from_row",
    "parse_killmail",
    "parse_package",
    "ZKillClient",
    "ZKillHTTPError",
    "ZKillProcessor",
    "KillFeedStats",
    "KillReport",
]

_LAZY = {
    "ZKillClient": ("eve_intel.zkill.client", "ZKillClient"),
    "ZKillHTTPError": ("eve_intel.zkill.client", "ZKillHTTPError"),
    "ZKillProcessor": ("eve_intel.zkill.processor", "ZKillProcessor"),
    "KillFeedStats": ("eve_intel.zkill.processor", "KillFeedStats"),
    "KillReport": ("eve_intel.zkill.processor", "KillReport"),
}


def __getattr__(name: str):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module = importlib.import_module(target[0])
    return getattr(module, target[1])


def __dir__() -> list[str]:
    return sorted(__all__)
