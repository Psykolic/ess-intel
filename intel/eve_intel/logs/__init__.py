"""Chatlogs locais do EVE: descoberta, tailer e watcher.

Sem dependência de Qt: o pipeline de intel (fase 2B/2C) consome as linhas daqui.
`watcher` entra sob demanda (importa repositórios do banco → evita ciclo).
"""

from .discover import (
    default_chatlogs_dir,
    describe_file,
    iter_log_files,
    parse_header_block,
)
from .models import ChatLine, LogFileMeta, SessionHeader, TruncationEvent
from .tailer import (
    LogfileTailer,
    PollResult,
    TailerError,
    TailerStats,
    detect_encoding,
)

__all__ = [
    "ChatLine",
    "LogFileMeta",
    "SessionHeader",
    "TruncationEvent",
    "default_chatlogs_dir",
    "describe_file",
    "iter_log_files",
    "parse_header_block",
    "LogfileTailer",
    "PollResult",
    "TailerError",
    "TailerStats",
    "detect_encoding",
    "ChatlogWatcher",
    "WatcherStats",
]

_LAZY = {
    "ChatlogWatcher": ("eve_intel.logs.watcher", "ChatlogWatcher"),
    "WatcherStats": ("eve_intel.logs.watcher", "WatcherStats"),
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
