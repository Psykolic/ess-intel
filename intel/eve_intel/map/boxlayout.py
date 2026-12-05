"""Disposição dos sistemas em caixas estilo Dotlan (Qt-free, determinística).

Cada sistema é uma caixa de ``BOX_W`` × ``BOX_H`` com folga ``GAP_W``/``GAP_H``
entre caixas. A posição de cena parte da coordenada do SDE perto da posição
real, com o norte para cima (o ``y`` do SDE cresce para o norte; na tela o
``y`` cresce para baixo). Depois, um relaxamento de pares afasta as caixas
sobrepostas.

O layout é calculado uma vez por entrada e guardado em memória. A mesma entrada
produz sempre o mesmo resultado, independente da ordem de ``nodes``: a chave do
cache é ordenada por ``system_id`` e o cálculo nunca usa o relógio.
"""

from __future__ import annotations

import math
import statistics
from functools import lru_cache

from .renderer import MapLayout

BOX_W = 92.0
BOX_H = 48.0
GAP_W = 12.0
GAP_H = 12.0

CELL_W = BOX_W + GAP_W
CELL_H = BOX_H + GAP_H

_MAX_PASSES = 1500
_MAX_ROUNDS = 20
_ENLARGE = 2.0


def box_layout(layout: MapLayout) -> dict[int, tuple[float, float]]:
    """Centro (x, y) de cada sistema em unidades de cena.

    As caixas nunca se sobrepõem, inclusive com coordenadas idênticas ou com
    um único sistema. O resultado é cacheado em memória e independe da ordem
    de ``layout.nodes``.
    """
    key = _layout_key(layout)
    return {
        system_id: (x, y)
        for system_id, x, y in _compute_cached(key)
    }


# ---------------------------------------------------------------------- #
# Cache                                                                    #
# ---------------------------------------------------------------------- #


_NodeRow = tuple[int, float, float]
_LayoutKey = tuple[_NodeRow, ...]


def _layout_key(layout: MapLayout) -> _LayoutKey:
    return tuple(
        sorted((node.system_id, node.x, node.y) for node in layout.nodes)
    )


@lru_cache(maxsize=16)
def _compute_cached(key: _LayoutKey) -> tuple[tuple[int, float, float], ...]:
    if not key:
        return ()

    ids = [system_id for system_id, _, _ in key]
    xs = [x for _, x, _ in key]
    ys = [-y for _, _, y in key]   # norte do SDE para cima na tela

    scale = _initial_scale(xs, ys)
    min_x = min(xs)
    min_y = min(ys)
    points = [
        [(x - min_x) * scale, (y - min_y) * scale]
        for x, y in zip(xs, ys, strict=True)
    ]

    for _ in range(_MAX_ROUNDS):
        _relax(points)
        if not _has_overlap(points):
            break
        # ainda há sobreposição: amplia tudo e repete o relaxamento
        points = [[x * _ENLARGE, y * _ENLARGE] for x, y in points]
    else:
        # reserva determinística para nunca devolver caixas sobrepostas
        points = _grid_fallback(points)

    return tuple(
        sorted((system_id, x, y) for system_id, (x, y) in zip(ids, points, strict=True))
    )


# ---------------------------------------------------------------------- #
# Cálculo                                                                  #
# ---------------------------------------------------------------------- #


def _initial_scale(xs: list[float], ys: list[float]) -> float:
    """Escala que põe a mediana da distância ao vizinho mais próximo na célula."""
    if len(xs) < 2:
        return 1.0
    nearest: list[float] = []
    for i, (x, y) in enumerate(zip(xs, ys, strict=True)):
        best = math.inf
        for j, (other_x, other_y) in enumerate(zip(xs, ys, strict=True)):
            if i == j:
                continue
            distance = math.hypot(x - other_x, y - other_y)
            if distance < best:
                best = distance
        nearest.append(best)
    median = statistics.median(nearest)
    if median <= 0.0:
        return 1.0
    return max(CELL_W, CELL_H) * 0.85 / median


def _relax(points: list[list[float]]) -> None:
    """Afasta cada par de caixas sobrepostas, até 1500 passagens."""
    count = len(points)
    for _ in range(_MAX_PASSES):
        moved = False
        for i in range(count):
            ax, ay = points[i]
            for j in range(i + 1, count):
                bx, by = points[j]
                dx = bx - ax
                dy = by - ay
                ox = CELL_W - abs(dx)
                oy = CELL_H - abs(dy)
                if ox <= 0.0 or oy <= 0.0:
                    continue
                if ox / CELL_W < oy / CELL_H:
                    step = (ox / 2.0 + 0.5) * (1.0 if dx >= 0.0 else -1.0)
                    ax -= step
                    points[i][0] = ax
                    points[j][0] = bx + step
                else:
                    step = (oy / 2.0 + 0.5) * (1.0 if dy >= 0.0 else -1.0)
                    ay -= step
                    points[i][1] = ay
                    points[j][1] = by + step
                moved = True
        if not moved:
            return


def _has_overlap(points: list[list[float]]) -> bool:
    count = len(points)
    for i in range(count):
        ax, ay = points[i]
        for j in range(i + 1, count):
            bx, by = points[j]
            if abs(bx - ax) < BOX_W and abs(by - ay) < BOX_H:
                return True
    return False


def _grid_fallback(points: list[list[float]]) -> list[list[float]]:
    """Última reserva: uma caixa por célula, sem sobreposição.

    Só entra em cena se o relaxamento não separar tudo dentro do limite. Mantém
    a ordem vertical aproximada (norte primeiro) e é determinística.
    """
    count = len(points)
    columns = max(1, math.ceil(math.sqrt(count)))
    ordered = sorted(
        range(count),
        key=lambda index: (points[index][1], points[index][0], index),
    )
    result: list[list[float]] = [[0.0, 0.0] for _ in range(count)]
    for position, index in enumerate(ordered):
        row, column = divmod(position, columns)
        result[index] = [column * CELL_W, row * CELL_H]
    return result


__all__ = ["BOX_W", "BOX_H", "GAP_W", "GAP_H", "box_layout"]
