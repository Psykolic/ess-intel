"""Repositórios de acesso a dados (SQLite).

Nesta fase: escrita do SDE e leitura de sistemas/distâncias.
As camadas de intel/kills ganham seus repositórios nas fases seguintes.
"""

from .sde import (
    SdeImportBlocked,
    current_version,
    replace_topology,
    save_distances,
)
from .systems import (
    find_system,
    list_systems,
    load_adjacency,
    load_distances,
    neighbors,
)

__all__ = [
    "SdeImportBlocked",
    "current_version",
    "replace_topology",
    "save_distances",
    "find_system",
    "list_systems",
    "load_adjacency",
    "load_distances",
    "neighbors",
]
