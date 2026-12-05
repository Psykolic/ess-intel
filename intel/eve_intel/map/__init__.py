"""Mapa interativo de stargates.

Carregamento preguiçoso: `styles`/`renderer`/`data` não dependem de Qt e entram
diretamente (testáveis headless); `items`/`scene`/`view` importam PySide6 e são
resolvidos sob demanda.
"""

from . import styles
from .data import MapData
from .renderer import (
    MODE_PROXIMIDADE,
    MODE_REGIAO,
    LayoutEdge,
    LayoutNode,
    MapLayout,
    build_layout,
)

__all__ = [
    "MapData",
    "MapLayout",
    "LayoutNode",
    "LayoutEdge",
    "build_layout",
    "styles",
    "MODE_PROXIMIDADE",
    "MODE_REGIAO",
    "MapScene",
    "MapView",
    "SystemNodeItem",
    "GateEdgeItem",
    "GateFaceItem",
    "HomeStarItem",
]

_LAZY = {
    "MapScene": ("eve_intel.map.scene", "MapScene"),
    "MapView": ("eve_intel.map.view", "MapView"),
    "SystemNodeItem": ("eve_intel.map.items", "SystemNodeItem"),
    "GateEdgeItem": ("eve_intel.map.items", "GateEdgeItem"),
    "GateFaceItem": ("eve_intel.map.items", "GateFaceItem"),
    "HomeStarItem": ("eve_intel.map.items", "HomeStarItem"),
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
