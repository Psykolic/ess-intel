"""MapData: dados do mapa a partir do banco (Qt-free, testável)."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from .renderer import LayoutNode


@dataclass(frozen=True)
class MapData:
    """Snapshot do mundo para o mapa (home, sistemas, gates e distâncias)."""

    home_id: int
    home_region_id: int
    systems: dict[int, LayoutNode]
    gates: tuple[tuple[int, int], ...]

    @classmethod
    def from_dict(
        cls,
        *,
        home_id: int,
        home_region_id: int,
        systems: Mapping[int, LayoutNode],
        gates: tuple[tuple[int, int], ...],
    ) -> MapData:
        return cls(
            home_id=home_id,
            home_region_id=home_region_id,
            systems=dict(systems),
            gates=tuple(gates),
        )

    @classmethod
    def from_db(cls, conn: sqlite3.Connection, home_id: int) -> MapData:
        """Monta o snapshot: sistemas + gates + distâncias persistidas do home."""
        from ..db.repositories.systems import (
            load_adjacency,
            load_distances,
            system_region,
        )
        from ..sde.models import System  # noqa: F401  (documentação de tipo)

        rows = conn.execute(
            "SELECT s.system_id, s.name, s.region_id, s.x, s.y, s.security, r.name AS region_name "
            "FROM systems s JOIN regions r ON r.region_id = s.region_id"
        ).fetchall()
        if not rows:
            raise ValueError("SDE nao importado: tabela systems vazia")

        distances = load_distances(conn, home_id)
        systems: dict[int, LayoutNode] = {}
        for row in rows:
            systems[row["system_id"]] = LayoutNode(
                system_id=row["system_id"],
                name=row["name"] or f"#{row['system_id']}",
                region_id=row["region_id"],
                x=float(row["x"] or 0.0),
                y=float(row["y"] or 0.0),
                security=row["security"],
                distance=distances.get(row["system_id"]),
                is_home=row["system_id"] == home_id,
                region_name=row["region_name"] or "",
            )

        adjacency = load_adjacency(conn)
        gates: set[tuple[int, int]] = set()
        for from_system, neighbors in adjacency.items():
            for to_system in neighbors:
                if from_system == to_system:
                    continue
                gates.add((min(from_system, to_system), max(from_system, to_system)))

        region = system_region(conn, home_id)
        region_id = region.region_id if region else systems[home_id].region_id

        return cls(
            home_id=home_id,
            home_region_id=region_id,
            systems=systems,
            gates=tuple(sorted(gates)),
        )
