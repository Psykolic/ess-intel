"""Posicionamento de rótulos sem colisão (Qt-free, testável).

Rótulos têm tamanho fixo em **pixels de tela**; o espaço que ocupam na cena
encolhe com o zoom (`px / zoom`). Por ordem de prioridade (home, depois mais
perto do home, depois nome) cada rótulo tenta direita → esquerda → cima →
baixo; o primeiro lado que não cruza outro rótulo já posto nem o círculo de
outro nó ganha. Sem lado livre o rótulo fica oculto (o nome segue no hover e
no tooltip). O home sempre aparece.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

RIGHT, LEFT, TOP, BOTTOM = "right", "left", "top", "bottom"
SIDES = (RIGHT, LEFT, TOP, BOTTOM)


@dataclass(frozen=True)
class LabelBox:
    key: int
    x: float              # centro do nó (cena)
    y: float
    width_px: float
    height_px: float
    offset_px: float      # do centro do nó até a borda do rótulo (tela)
    node_radius: float    # raio do nó (cena)
    priority: tuple       # menor = antes
    forced: bool = False  # aparece mesmo colidindo (home)


Rect = tuple[float, float, float, float]   # x0, y0, x1, y1


def label_rect(box: LabelBox, side: str, zoom: float) -> Rect:
    """Retângulo do rótulo na cena para o lado escolhido."""
    s = 1.0 / max(zoom, 1e-6)
    w, h, off = box.width_px * s, box.height_px * s, box.offset_px * s
    if side == RIGHT:
        return (box.x + off, box.y - h / 2, box.x + off + w, box.y + h / 2)
    if side == LEFT:
        return (box.x - off - w, box.y - h / 2, box.x - off, box.y + h / 2)
    if side == TOP:
        return (box.x - w / 2, box.y - off - h, box.x + w / 2, box.y - off)
    return (box.x - w / 2, box.y + off, box.x + w / 2, box.y + off + h)


def place_labels(boxes: Sequence[LabelBox], zoom: float) -> dict[int, str | None]:
    """key → lado escolhido (None = oculto)."""
    circles = [_circle(box, zoom) for box in boxes]
    placed: list[Rect] = []
    result: dict[int, str | None] = {}
    for box in sorted(boxes, key=lambda b: b.priority):
        chosen: str | None = None
        for side in SIDES:
            rect = label_rect(box, side, zoom)
            if _free(rect, placed) and _free(rect, (c for c, key in circles if key != box.key)):
                chosen = side
                break
        if chosen is None and box.forced:
            chosen = RIGHT
        if chosen is not None:
            placed.append(label_rect(box, chosen, zoom))
        result[box.key] = chosen
    return result


def _circle(box: LabelBox, zoom: float) -> tuple[Rect, int]:
    r = box.node_radius + 2.0 / max(zoom, 1e-6)
    return (box.x - r, box.y - r, box.x + r, box.y + r), box.key


def _free(rect: Rect, others: Iterable[Rect]) -> bool:
    return not any(_overlaps(rect, other) for other in others)


def _overlaps(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


__all__ = ["BOTTOM", "LEFT", "LabelBox", "RIGHT", "SIDES", "TOP", "label_rect", "place_labels"]
