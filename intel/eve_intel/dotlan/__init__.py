"""DOTLAN: RSS "Live Ticker" (contexto regional) e links de sistema.

Importação preguiçosa como em `zkill`: `models` é puro e entra eager;
`client`/`importer` só quando usados.
"""

from .models import (
    TYPE_CONSTELLATION,
    TYPE_REGION,
    TYPE_SYSTEM,
    DotlanFeed,
    DotlanItem,
    DotlanParseError,
    DotlanRef,
    kind_of,
    parse_feed,
)

__all__ = [
    "TYPE_CONSTELLATION",
    "TYPE_REGION",
    "TYPE_SYSTEM",
    "DotlanFeed",
    "DotlanItem",
    "DotlanParseError",
    "DotlanRef",
    "kind_of",
    "parse_feed",
    "DotlanClient",
    "DotlanHTTPError",
    "Association",
    "FeedReport",
    "associate",
    "check_feed",
    "import_feed",
]

_LAZY = {
    "DotlanClient": ("eve_intel.dotlan.client", "DotlanClient"),
    "DotlanHTTPError": ("eve_intel.dotlan.client", "DotlanHTTPError"),
    "Association": ("eve_intel.dotlan.importer", "Association"),
    "FeedReport": ("eve_intel.dotlan.importer", "FeedReport"),
    "associate": ("eve_intel.dotlan.importer", "associate"),
    "check_feed": ("eve_intel.dotlan.importer", "check_feed"),
    "import_feed": ("eve_intel.dotlan.importer", "import_feed"),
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
