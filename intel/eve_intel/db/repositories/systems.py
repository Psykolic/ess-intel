"""Leitura de sistemas, adjacência e distâncias (para o grafo e a GUI)."""

from __future__ import annotations

import sqlite3

from ...sde.models import Region, System


def _row_to_system(row: sqlite3.Row) -> System:
    return System(
        system_id=row["system_id"],
        name=row["name"],
        region_id=row["region_id"],
        x=row["x"],
        y=row["y"],
        security=row["security"],
    )


def find_system(conn: sqlite3.Connection, name_or_id: str | int) -> System | None:
    """Resolve por nome (case-insensitive) ou ID numérico."""
    if isinstance(name_or_id, int) or (isinstance(name_or_id, str) and name_or_id.isdigit()):
        try:
            system_id = int(name_or_id)
        except ValueError:
            system_id = -1
        row = conn.execute(
            "SELECT s.*, r.name AS region_name FROM systems s "
            "JOIN regions r ON r.region_id = s.region_id WHERE s.system_id = ?",
            (system_id,),
        ).fetchone()
        return _row_to_system(row) if row else None

    row = conn.execute(
        "SELECT s.*, r.name AS region_name FROM systems s "
        "JOIN regions r ON r.region_id = s.region_id "
        "WHERE lower(s.name) = lower(?)",
        (name_or_id,),
    ).fetchone()
    return _row_to_system(row) if row else None


def list_systems(conn: sqlite3.Connection, region_id: int | None = None) -> list[System]:
    """Sistemas (todos ou por região), ordenados por nome."""
    if region_id is None:
        rows = conn.execute("SELECT * FROM systems ORDER BY name").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM systems WHERE region_id = ? ORDER BY name", (region_id,)
        ).fetchall()
    return [_row_to_system(row) for row in rows]


def regions(conn: sqlite3.Connection) -> list[Region]:
    rows = conn.execute("SELECT * FROM regions ORDER BY name").fetchall()
    return [Region(region_id=row["region_id"], name=row["name"]) for row in rows]


def load_adjacency(conn: sqlite3.Connection) -> dict[int, tuple[int, ...]]:
    """Grafo completo de stargates permanentes (adjacência em memória)."""
    adjacency: dict[int, set[int]] = {}
    for row in conn.execute("SELECT from_system, to_system FROM gates"):
        adjacency.setdefault(row["from_system"], set()).add(row["to_system"])
    return {system: tuple(sorted(neighbors)) for system, neighbors in adjacency.items()}


def load_distances(conn: sqlite3.Connection, home_system_id: int) -> dict[int, int | None]:
    """Distâncias persistidas de um home (NULL → None = sem rota por gates)."""
    rows = conn.execute(
        "SELECT system_id, distance FROM distances WHERE home_system_id = ?",
        (home_system_id,),
    ).fetchall()
    return {row["system_id"]: row["distance"] for row in rows}


def neighbors(conn: sqlite3.Connection, system_id: int) -> list[int]:
    """Sistemas diretamente ligados por stargate."""
    rows = conn.execute(
        "SELECT to_system FROM gates WHERE from_system = ? ORDER BY to_system",
        (system_id,),
    ).fetchall()
    return [row["to_system"] for row in rows]


def all_system_ids(conn: sqlite3.Connection) -> set[int]:
    """Todos os IDs de sistemas importados (inclui isolados sem gates)."""
    rows = conn.execute("SELECT system_id FROM systems").fetchall()
    return {row["system_id"] for row in rows}


def system_region(conn: sqlite3.Connection, system_id: int) -> Region | None:
    row = conn.execute(
        "SELECT r.region_id, r.name FROM regions r "
        "JOIN systems s ON s.region_id = r.region_id WHERE s.system_id = ?",
        (system_id,),
    ).fetchone()
    return Region(region_id=row["region_id"], name=row["name"]) if row else None
