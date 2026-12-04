"""SDE: importação versionada e grafo de distâncias por stargates.

Pacote carregado de forma preguiçosa: `models` (sem dependências internas) entra
diretamente; `reader`/`graph`/`importer`/`service` importam sob demanda para
evitar ciclo com `eve_intel.db.repositories` (que precisa de `sde.models`).
"""

from .models import Gate, Region, SdeDataset, SdeVersion, System

__all__ = [
    "Gate",
    "Region",
    "System",
    "SdeDataset",
    "SdeVersion",
    "SdeContainer",
    "SdeReadError",
    "StargateGraph",
    "download_sde",
    "open_container",
    "graph_from_db",
    "distances_with_home",
    "import_sde",
    "parse_dataset",
    "in_range",
]

_LAZY = {
    "SdeContainer": ("eve_intel.sde.reader", "SdeContainer"),
    "SdeReadError": ("eve_intel.sde.reader", "SdeReadError"),
    "download_sde": ("eve_intel.sde.reader", "download_sde"),
    "open_container": ("eve_intel.sde.reader", "open_container"),
    "StargateGraph": ("eve_intel.sde.graph", "StargateGraph"),
    "graph_from_db": ("eve_intel.sde.graph", "graph_from_db"),
    "distances_with_home": ("eve_intel.sde.graph", "distances_with_home"),
    "in_range": ("eve_intel.sde.graph", "in_range"),
    "import_sde": ("eve_intel.sde.importer", "import_sde"),
    "parse_dataset": ("eve_intel.sde.importer", "parse_dataset"),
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
