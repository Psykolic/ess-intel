"""Escrita do SDE: substituição transacional da topologia + distâncias.

Regras:
- uma transação única por importação (nada de banco pela metade);
- regiões antes de sistemas (FK), sistemas antes de gates;
- `force` apaga dados derivados (menções, kills, alertas, DOTLAN) que referenciam
  sistemas; sem `force` e com dependentes, a importação é bloqueada;
- distâncias são zeradas: quem chamou recalcula em seguida (troca de home/topologia).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ...sde.models import SdeDataset, SdeVersion

DEPENDENT_TABLES = ("mentions", "kills", "alerts", "dotlan_events")

# Linhas que de fato referenciam a topologia. Item DOTLAN sem associação
# (`system_id`/`region_id` nulos — ex.: importado antes do SDE) não depende dela:
# não bloqueia a importação e sobrevive para ser promovido na reimportação.
_DEPENDENT_FILTER = {
    "dotlan_events": "system_id IS NOT NULL OR region_id IS NOT NULL",
}


def _where(table: str) -> str:
    condition = _DEPENDENT_FILTER.get(table)
    return f" WHERE {condition}" if condition else ""


class SdeImportBlocked(RuntimeError):
    """Importação bloquada por dados dependentes (use force=True)."""

    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts
        detail = ", ".join(f"{name}={count}" for name, count in counts.items())
        super().__init__(
            f"importacao bloqueada: dados dependentes existem ({detail}); "
            "use force=True para substituir a topologia e apagar esses dados"
        )


def replace_topology(
    conn: sqlite3.Connection,
    dataset: SdeDataset,
    force: bool = False,
) -> SdeVersion:
    """Substitui regiões/sistemas/gates pela versão importada. Uma transação."""
    now = datetime.now(timezone.utc).isoformat()

    with conn:  # transação atômica
        if not force:
            counts = _dependent_counts(conn)
            if any(counts.values()):
                # `with conn` faz o rollback ao propagar a exceção
                raise SdeImportBlocked(counts)

        for table in DEPENDENT_TABLES:
            conn.execute(f"DELETE FROM {table}{_where(table)}")
        for table in ("distances", "gates", "systems", "regions"):
            conn.execute(f"DELETE FROM {table}")

        conn.executemany(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            [(r.region_id, r.name, dataset.build) for r in dataset.regions],
        )
        conn.executemany(
            "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    s.system_id,
                    s.name,
                    s.region_id,
                    s.x,
                    s.y,
                    s.security,
                    dataset.build,
                )
                for s in dataset.systems
            ],
        )

        # gates bidirecionais: cada ligação vira as duas direções
        edges: set[tuple[int, int]] = set()
        for gate in dataset.gates:
            edges.add((gate.from_system, gate.to_system))
            edges.add((gate.to_system, gate.from_system))
        conn.executemany(
            "INSERT INTO gates (from_system, to_system, sde_version) VALUES (?, ?, ?)",
            [(a, b, dataset.build) for a, b in sorted(edges)],
        )

        conn.executemany(
            "INSERT OR REPLACE INTO sde_meta (key, value) VALUES (?, ?)",
            [
                ("build", dataset.build),
                ("source", dataset.source),
                ("imported_at", now),
                ("systems", str(len(dataset.systems))),
                ("regions", str(len(dataset.regions))),
                ("gates", str(len(edges))),
            ],
        )

    return SdeVersion(
        build=dataset.build,
        source=dataset.source,
        systems=len(dataset.systems),
        regions=len(dataset.regions),
        gates=len(edges),
    )


def save_distances(
    conn: sqlite3.Connection,
    home_system_id: int,
    distances: dict[int, int | None],
) -> int:
    """Grava (substituindo) o mapa de distâncias de um home. NULL = sem rota."""
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute(
            "DELETE FROM distances WHERE home_system_id = ?", (home_system_id,)
        )
        conn.executemany(
            "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
            "VALUES (?, ?, ?, ?)",
            [
                (home_system_id, system_id, distance, now)
                for system_id, distance in distances.items()
            ],
        )
    return len(distances)


def current_version(conn: sqlite3.Connection) -> dict[str, str] | None:
    """Metadados da versão do SDE aplicada, se houver."""
    rows = conn.execute("SELECT key, value FROM sde_meta").fetchall()
    if not rows:
        return None
    return {row["key"]: row["value"] for row in rows}


def _dependent_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in DEPENDENT_TABLES:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}{_where(table)}").fetchone()[0]
    return counts
