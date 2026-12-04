"""Grafo de stargates permanentes e cálculo de distâncias por BFS.

Especificação (seção 2, fonte SDE): "Calcular distâncias por busca em largura no
grafo completo de gates permanentes antes de aplicar o recorte visual" e
"Exibir 'sem rota por gates' para sistemas desconectados".

Decisões:
- BFS a partir do home percorre o grafo completo (~8.000 nós, ~6.000 arestas):
  dezenas de milissegundos, sem necessidade de cache incremental por agora;
- sistema sem rota → distância `None` (gravada como NULL no banco);
- recálculo disparado por mudança de home ou de topologia (novo import).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping

from ..db.repositories.systems import load_adjacency


class StargateGraph:
    """Adjacência + BFS de menores distâncias."""

    def __init__(self, adjacency: Mapping[int, Iterable[int]]):
        self._adjacency: dict[int, tuple[int, ...]] = {
            int(node): tuple(sorted({int(n) for n in neighbors}))
            for node, neighbors in adjacency.items()
        }

    # ------------------------------------------------------------------ #

    @classmethod
    def from_edges(cls, edges: Iterable[tuple[int, int]]) -> StargateGraph:
        adjacency: dict[int, set[int]] = {}
        for a, b in edges:
            if a == b:
                continue
            adjacency.setdefault(a, set()).add(b)
            adjacency.setdefault(b, set()).add(a)
        return cls(adjacency)

    def __len__(self) -> int:
        return len(self._adjacency)

    @property
    def node_count(self) -> int:
        return len(self._adjacency)

    @property
    def edge_count(self) -> int:
        return sum(len(neighbors) for neighbors in self._adjacency.values()) // 2

    # ------------------------------------------------------------------ #

    def neighbors(self, system_id: int) -> tuple[int, ...]:
        return self._adjacency.get(system_id, ())

    def ensure_nodes(self, system_ids: Iterable[int]) -> None:
        """Garante nós isolados (sistemas sem gate) presentes no grafo."""
        for system_id in system_ids:
            self._adjacency.setdefault(int(system_id), ())

    # ------------------------------------------------------------------ #

    def distances_from(self, start: int) -> dict[int, int | None]:
        """BFS completa a partir de `start`. Inalcançáveis → None."""
        if start not in self._adjacency:
            return {}

        distances: dict[int, int | None] = {start: 0}
        queue: deque[int] = deque([start])
        visited = {start}

        while queue:
            current = queue.popleft()
            next_distance = (distances[current] or 0) + 1
            for neighbor in self._adjacency.get(current, ()):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                distances[neighbor] = next_distance
                queue.append(neighbor)

        for node in self._adjacency:
            distances.setdefault(node, None)  # desconexos: sem rota
        return distances

    def path(self, start: int, goal: int) -> list[int] | None:
        """Menor caminho por gates (para depuração e links)."""
        if start not in self._adjacency or goal not in self._adjacency:
            return None
        if start == goal:
            return [start]

        parents: dict[int, int] = {}
        queue: deque[int] = deque([start])
        visited = {start}
        while queue:
            current = queue.popleft()
            for neighbor in self._adjacency.get(current, ()):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                parents[neighbor] = current
                if neighbor == goal:
                    path = [goal]
                    while path[-1] != start:
                        path.append(parents[path[-1]])
                    return list(reversed(path))
                queue.append(neighbor)
        return None


def graph_from_db(conn) -> StargateGraph:
    """Constrói o grafo completo a partir das gates persistidas."""
    return StargateGraph(load_adjacency(conn))


def distances_with_home(
    conn, home_system_id: int, graph: StargateGraph | None = None
) -> dict[int, int | None]:
    """Distâncias do home; `None` = sem rota por gates."""
    graph = graph or graph_from_db(conn)
    return graph.distances_from(home_system_id)


def in_range(
    distances: Mapping[int, int | None], system_id: int, min_jumps: int, max_jumps: int
) -> bool:
    """Regra de alerta: min ≤ distância ≤ máximo, limites inclusivos.

    Home tem distância zero. Sistema sem rota (`None`) nunca está na faixa.
    """
    distance = distances.get(system_id)
    if distance is None:
        return False
    return min_jumps <= distance <= max_jumps
