"""Rota destacada do sistema alvo até o home (Qt-free).

Usa somente as arestas do layout em exibição: um trecho que sairia do recorte
(proximidade ou região) não entra na rota. A busca é em largura, então o
caminho tem o menor número de saltos; empates são resolvidos pelo menor
`system_id` (vizinhos visitados em ordem crescente).
"""

from __future__ import annotations

from collections import deque

from .renderer import MapLayout


def route_to_home(layout: MapLayout, target_id: int) -> tuple[int, ...]:
    """Menor caminho de `target_id` até o home usando as arestas do layout.

    Devolve a sequência completa, do alvo ao home, ou `()` quando não há
    caminho dentro do layout (alvo ou home fora do recorte, sistema
    desconectado, etc.). O próprio home devolve `(home_id,)` — sem trechos
    para desenhar.
    """
    home_id = layout.home_id
    if target_id == home_id:
        return (target_id,)

    nodes = {node.system_id for node in layout.nodes}
    if target_id not in nodes or home_id not in nodes:
        return ()

    adjacency: dict[int, set[int]] = {system_id: set() for system_id in nodes}
    for edge in layout.edges:
        source, target = edge.from_system, edge.to_system
        if source in adjacency and target in adjacency and source != target:
            adjacency[source].add(target)
            adjacency[target].add(source)

    # BFS a partir do alvo, vizinhos em ordem crescente: a primeira descoberta
    # de um nó é o caminho mais curto e, no empate, o de menores ids.
    previous: dict[int, int | None] = {target_id: None}
    queue: deque[int] = deque([target_id])
    while queue:
        current = queue.popleft()
        if current == home_id:
            break
        for neighbor in sorted(adjacency[current]):
            if neighbor not in previous:
                previous[neighbor] = current
                queue.append(neighbor)

    if home_id not in previous:
        return ()

    path = [home_id]
    while path[-1] != target_id:
        parent = previous[path[-1]]
        if parent is None:   # inalcançável (não deveria acontecer)
            return ()
        path.append(parent)
    path.reverse()
    return tuple(path)


__all__ = ["route_to_home"]
