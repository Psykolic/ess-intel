"""Disposição dos sistemas numa grade hexagonal (Qt-free, determinística).

Hexágonos "pointy-top" com coordenadas axiais ``(q, r)``: o centro da célula é
``(√3·R·(q + r/2), 1.5·R·r)`` e os seis vizinhos são
``(1,0) (1,-1) (0,-1) (-1,0) (-1,1) (0,1)``.

O layout é calculado uma vez por entrada e guardado em memória. A mesma
entrada produz sempre o mesmo resultado, independente da ordem de ``nodes`` e
``edges``: usa número fixo de iterações e semente fixa, nunca o relógio.
Primeiro uma colocação em largura a partir do home orientada pelo SDE; depois
um recozimento simulado curto que troca pares de sistemas de célula.
"""

from __future__ import annotations

import math
import random
from collections import deque
from functools import lru_cache

from .renderer import LayoutNode, MapLayout

SQRT3 = math.sqrt(3.0)

# vizinhos axiais na ordem canônica do plano (pointy-top)
_AXIAL_NEIGHBORS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, 0),
    (-1, 1),
    (0, 1),
)

_ITERATIONS = 50_000
_SEED = 20261205
_ORIENT_WEIGHT = 0.02
_TEMPERATURE_START = 0.1
_TEMPERATURE_END = 0.001


def hex_distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Distância em passos hexagonais entre duas células axiais."""
    dq = a[0] - b[0]
    dr = a[1] - b[1]
    return (abs(dq) + abs(dr) + abs(dq + dr)) // 2


def hex_center(cell: tuple[int, int], radius: float) -> tuple[float, float]:
    """Centro (x, y) da célula axial num hexágono pointy-top de raio `radius`."""
    q, r = cell
    return (SQRT3 * radius * (q + r / 2.0), 1.5 * radius * r)


def hex_layout(layout: MapLayout) -> dict[int, tuple[int, int]]:
    """Célula axial de cada sistema do layout (system_id → (q, r)).

    Uma célula por sistema, sem sobreposição, home em ``(0, 0)``. Sistemas
    ligados preferem células vizinhas e a orientação ``(x, y)`` do SDE é
    preservada quando possível. O resultado é cacheado em memória.
    """
    key = _layout_key(layout)
    return dict(_compute_cached(key))


# ---------------------------------------------------------------------- #
# Cache                                                                    #
# ---------------------------------------------------------------------- #


_NodeRow = tuple[int, float, float, int | None, bool]
_LayoutKey = tuple[int, tuple[_NodeRow, ...], tuple[tuple[int, int], ...]]


def _layout_key(layout: MapLayout) -> _LayoutKey:
    nodes = tuple(
        sorted(
            (node.system_id, node.x, node.y, node.distance, node.is_home)
            for node in layout.nodes
        )
    )
    edges = tuple(
        sorted(
            {
                (min(edge.from_system, edge.to_system), max(edge.from_system, edge.to_system))
                for edge in layout.edges
                if edge.from_system != edge.to_system
            }
        )
    )
    return (layout.home_id, nodes, edges)


@lru_cache(maxsize=16)
def _compute_cached(key: _LayoutKey) -> tuple[tuple[int, int, int], ...]:
    home_id, node_rows, edges = key
    nodes = {
        system_id: LayoutNode(
            system_id=system_id,
            name="",
            region_id=0,
            x=x,
            y=y,
            security=None,
            distance=distance,
            is_home=is_home,
        )
        for system_id, x, y, distance, is_home in node_rows
    }
    return tuple(sorted(_compute_layout(nodes, edges, home_id).items()))


# ---------------------------------------------------------------------- #
# Cálculo                                                                  #
# ---------------------------------------------------------------------- #


def _compute_layout(
    nodes: dict[int, LayoutNode],
    edges: tuple[tuple[int, int], ...],
    home_id: int,
) -> dict[int, tuple[int, int]]:
    if not nodes:
        return {}
    if home_id not in nodes:
        raise ValueError(f"home {home_id} nao esta entre os sistemas")

    ids = sorted(nodes)
    node_of = nodes

    adjacency: dict[int, list[int]] = {system_id: [] for system_id in ids}
    for a, b in edges:
        if a == b or a not in nodes or b not in nodes:
            continue
        adjacency[a].append(b)
        adjacency[b].append(a)
    for neighbours in adjacency.values():
        neighbours.sort()

    cells = _initial_placement(ids, node_of, adjacency, home_id)
    if any(adjacency.values()):
        _anneal(cells, adjacency, node_of, home_id)
    return cells


def _initial_placement(
    ids: list[int],
    nodes: dict[int, LayoutNode],
    adjacency: dict[int, list[int]],
    home_id: int,
) -> dict[int, tuple[int, int]]:
    cells: dict[int, tuple[int, int]] = {home_id: (0, 0)}
    occupied: dict[tuple[int, int], int] = {(0, 0): home_id}

    queue = deque([home_id])
    while queue:
        parent = queue.popleft()
        for child in adjacency[parent]:
            if child in cells:
                continue
            cell = _pick_free_neighbour(parent, child, cells, occupied, nodes)
            if cell is None:
                cell = _pick_free_cell_near_origin(child, nodes, occupied)
            if cell is None:  # pragma: no cover - grade infinita
                raise RuntimeError("grade hexagonal sem celula livre")
            cells[child] = cell
            occupied[cell] = child
            queue.append(child)

    # componentes sem rota até o home: coloca em anéis ao redor da origem,
    # orientando pela direção do SDE quando ela existe
    for system_id in ids:
        if system_id in cells:
            continue
        cell = _pick_free_cell_near_origin(system_id, nodes, occupied)
        if cell is None:  # pragma: no cover - grade infinita
            raise RuntimeError("grade hexagonal sem celula livre")
        cells[system_id] = cell
        occupied[cell] = system_id

    return cells


def _pick_free_neighbour(
    parent: int,
    child: int,
    cells: dict[int, tuple[int, int]],
    occupied: dict[tuple[int, int], int],
    nodes: dict[int, LayoutNode],
) -> tuple[int, int] | None:
    parent_cell = cells[parent]
    free = [
        (parent_cell[0] + dq, parent_cell[1] + dr)
        for dq, dr in _AXIAL_NEIGHBORS
    ]
    free = [cell for cell in free if cell not in occupied]
    if not free:
        return None

    sde_dx = nodes[child].x - nodes[parent].x
    sde_dy = nodes[child].y - nodes[parent].y
    if sde_dx == 0.0 and sde_dy == 0.0:
        return min(free)

    scored = []
    for cell in free:
        direction = _cell_direction(parent_cell, cell)
        scored.append((_angle_between(direction, (sde_dx, sde_dy)), cell))
    scored.sort()
    return scored[0][1]


def _pick_free_cell_near_origin(
    system_id: int,
    nodes: dict[int, LayoutNode],
    occupied: dict[tuple[int, int], int],
) -> tuple[int, int] | None:
    node = nodes[system_id]
    direction = (node.x, node.y)
    has_direction = direction[0] != 0.0 or direction[1] != 0.0
    limit = len(nodes) + 2
    for ring in range(0, limit + 1):
        ring_cells = [
            cell
            for cell in _cells_at_distance(ring)
            if cell not in occupied
        ]
        if not ring_cells:
            continue
        if not has_direction:
            return min(ring_cells)
        scored = [
            (_angle_between(_cell_direction((0, 0), cell), direction), cell)
            for cell in ring_cells
        ]
        scored.sort()
        return scored[0][1]
    return None  # pragma: no cover - grade infinita


def _cells_at_distance(distance: int) -> list[tuple[int, int]]:
    if distance == 0:
        return [(0, 0)]
    cells: list[tuple[int, int]] = []
    for q in range(-distance, distance + 1):
        for r in range(-distance, distance + 1):
            if hex_distance((q, r), (0, 0)) == distance:
                cells.append((q, r))
    cells.sort()
    return cells


# ---------------------------------------------------------------------- #
# Recozimento simulado                                                     #
# ---------------------------------------------------------------------- #


def _anneal(
    cells: dict[int, tuple[int, int]],
    adjacency: dict[int, list[int]],
    nodes: dict[int, LayoutNode],
    home_id: int,
) -> None:
    movable = [system_id for system_id in sorted(cells) if system_id != home_id]
    if not movable:
        return

    rng = random.Random(_SEED)
    assignment = dict(cells)
    occupied = {cell: system_id for system_id, cell in assignment.items()}
    ratio = _TEMPERATURE_END / _TEMPERATURE_START

    for iteration in range(_ITERATIONS):
        temperature = _TEMPERATURE_START * ratio ** (iteration / (_ITERATIONS - 1))

        if rng.random() < 0.65:
            pair = _targeted_swap(
                movable, adjacency, assignment, occupied, nodes, rng, home_id
            )
        else:
            a = movable[rng.randrange(len(movable))]
            b = movable[rng.randrange(len(movable))]
            pair = None if a == b else (a, b)
        if pair is None:
            continue

        i, j = pair
        affected = _affected_edges(i, j, adjacency)
        before = sum(
            _edge_cost(a, b, assignment[a], assignment[b], nodes)
            for a, b in affected
        )
        _swap(assignment, occupied, i, j)
        after = sum(
            _edge_cost(a, b, assignment[a], assignment[b], nodes)
            for a, b in affected
        )
        delta = after - before

        if delta <= 0.0 or rng.random() < math.exp(-delta / temperature):
            continue
        _swap(assignment, occupied, i, j)

    cells.clear()
    cells.update(assignment)


def _targeted_swap(
    movable: list[int],
    adjacency: dict[int, list[int]],
    assignment: dict[int, tuple[int, int]],
    occupied: dict[tuple[int, int], int],
    nodes: dict[int, LayoutNode],
    rng: random.Random,
    home_id: int,
) -> tuple[int, int] | None:
    """Escolhe uma troca que aproxima `a` de um vizinho não vizinho de célula."""
    a = movable[rng.randrange(len(movable))]
    cell_a = assignment[a]
    bad = [b for b in adjacency[a] if hex_distance(cell_a, assignment[b]) != 1]
    if bad:
        b = bad[rng.randrange(len(bad))]
        target_cell = _best_cell_next_to(assignment[b], b, a, nodes)
        if target_cell is not None:
            other = occupied.get(target_cell)
            if other is not None and other != a and other != home_id:
                return (a, other)

    b = movable[rng.randrange(len(movable))]
    return None if a == b else (a, b)


def _best_cell_next_to(
    base_cell: tuple[int, int],
    base: int,
    target: int,
    nodes: dict[int, LayoutNode],
) -> tuple[int, int] | None:
    sde_dx = nodes[target].x - nodes[base].x
    sde_dy = nodes[target].y - nodes[base].y
    candidates = [
        (base_cell[0] + dq, base_cell[1] + dr) for dq, dr in _AXIAL_NEIGHBORS
    ]
    if not candidates:  # pragma: no cover - lista fixa de seis vizinhos
        return None
    if sde_dx == 0.0 and sde_dy == 0.0:
        candidates.sort()
        return candidates[0]
    scored = [
        (_angle_between(_cell_direction(base_cell, cell), (sde_dx, sde_dy)), cell)
        for cell in candidates
    ]
    scored.sort()
    return scored[0][1]


def _swap(
    assignment: dict[int, tuple[int, int]],
    occupied: dict[tuple[int, int], int],
    i: int,
    j: int,
) -> None:
    ci, cj = assignment[i], assignment[j]
    occupied[ci] = j
    occupied[cj] = i
    assignment[i], assignment[j] = cj, ci


def _affected_edges(
    i: int,
    j: int,
    adjacency: dict[int, list[int]],
) -> tuple[tuple[int, int], ...]:
    affected: set[tuple[int, int]] = set()
    for a, b in [(i, n) for n in adjacency[i]] + [(j, n) for n in adjacency[j]]:
        affected.add((min(a, b), max(a, b)))
    return tuple(sorted(affected))


def _edge_cost(
    a: int,
    b: int,
    cell_a: tuple[int, int],
    cell_b: tuple[int, int],
    nodes: dict[int, LayoutNode],
) -> float:
    if hex_distance(cell_a, cell_b) != 1:
        return 1.0
    sde_dx = nodes[b].x - nodes[a].x
    sde_dy = nodes[b].y - nodes[a].y
    if sde_dx == 0.0 and sde_dy == 0.0:
        return 0.0
    direction = _cell_direction(cell_a, cell_b)
    angle = _angle_between(direction, (sde_dx, sde_dy))
    return _ORIENT_WEIGHT * (angle / math.pi)


def _cell_direction(
    cell_a: tuple[int, int],
    cell_b: tuple[int, int],
) -> tuple[float, float]:
    dq = cell_b[0] - cell_a[0]
    dr = cell_b[1] - cell_a[1]
    return (SQRT3 * (dq + dr / 2.0), 1.5 * dr)


def _angle_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Menor ângulo (radianos, 0..π) entre dois vetores não nulos."""
    angle = math.atan2(a[1], a[0]) - math.atan2(b[1], b[0])
    return abs((angle + math.pi) % (2.0 * math.pi) - math.pi)
