"""Serviços de home e distâncias (usados pela CLI nesta fase, pela GUI depois)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..config import Preferences
from .graph import graph_from_db, in_range
from .models import System
from .reader import SdeReadError


class HomeNotFound(RuntimeError):
    """Home configurado não existe no SDE importado."""


class SdeNotImported(RuntimeError):
    """Nenhum SDE aplicado ao banco."""


@dataclass(frozen=True)
class HomeDistances:
    home: System
    distances: dict[int, int | None]
    unreachable: tuple[str, ...]

    def jumps_to(self, system_id: int) -> int | None:
        return self.distances.get(system_id)

    def is_in_range(self, system_id: int, prefs: Preferences) -> bool:
        return in_range(
            self.distances, system_id, prefs.min_jumps, prefs.max_jumps
        )


def require_home(conn: sqlite3.Connection, prefs: Preferences) -> System:
    """Resolve o home das prefs contra o SDE importado."""
    from ..db.repositories.systems import find_system

    if conn.execute("SELECT COUNT(*) FROM systems").fetchone()[0] == 0:
        raise SdeNotImported(
            "nenhum SDE importado; use --import-sde <arquivo> antes de calcular distâncias"
        )
    home = find_system(conn, prefs.home_system)
    if home is None:
        raise HomeNotFound(
            f"home '{prefs.home_system}' nao encontrado no SDE importado; "
            "ajuste com --set-home <sistema>"
        )
    return home


def recompute_distances_for_prefs(
    conn: sqlite3.Connection, prefs: Preferences
) -> HomeDistances:
    """Recalcula e persiste as distâncias do home atual das prefs.

    Disparado na troca de home, na troca de SDE/topologia e no bootstrap.
    """
    from ..db.repositories.sde import save_distances

    home = require_home(conn, prefs)
    graph = graph_from_db(conn)
    # sistemas sem gate (isolados) precisam existir no grafo para receber
    # distância NULL ("sem rota por gates") em vez de ficar fora do mapa
    from ..db.repositories.systems import all_system_ids

    graph.ensure_nodes(all_system_ids(conn))
    distances = graph.distances_from(home.system_id)
    save_distances(conn, home.system_id, distances)
    return HomeDistances(
        home=home,
        distances=distances,
        unreachable=tuple(),
    )


def set_home(conn: sqlite3.Connection, prefs: Preferences, name: str) -> Preferences:
    """Troca o home (validando contra o SDE), persiste prefs e recalcula."""
    from ..db.repositories.sde import save_distances
    from ..db.repositories.systems import all_system_ids, find_system

    target = find_system(conn, name)
    if target is None:
        raise SdeReadError(f"sistema nao encontrado no SDE: {name}")

    prefs.home_system = target.name
    graph = graph_from_db(conn)
    graph.ensure_nodes(all_system_ids(conn))
    save_distances(conn, target.system_id, graph.distances_from(target.system_id))
    return prefs


def set_home_by_id(conn: sqlite3.Connection, prefs: Preferences, system_id: int) -> Preferences:
    """Troca o home por ID (usado pelo mapa) e recalcula distâncias."""
    from ..db.repositories.sde import save_distances
    from ..db.repositories.systems import all_system_ids, find_system

    target = find_system(conn, system_id)
    if target is None:
        raise SdeReadError(f"sistema nao encontrado no SDE: id {system_id}")

    prefs.home_system = target.name
    graph = graph_from_db(conn)
    graph.ensure_nodes(all_system_ids(conn))
    save_distances(conn, target.system_id, graph.distances_from(target.system_id))
    return prefs


def distance_to(
    conn: sqlite3.Connection, prefs: Preferences, name: str
) -> tuple[System, int | None]:
    """Distância por gates de um sistema até o home atual."""
    from ..db.repositories.systems import find_system

    # checa SDE/home primeiro: sem import, a mensagem deve ser clara
    home = require_home(conn, prefs)

    target = find_system(conn, name)
    if target is None:
        raise SdeReadError(f"sistema nao encontrado no SDE: {name}")

    graph = graph_from_db(conn)
    from ..db.repositories.systems import all_system_ids

    graph.ensure_nodes(all_system_ids(conn))
    distances = graph.distances_from(home.system_id)
    return target, distances.get(target.system_id)
