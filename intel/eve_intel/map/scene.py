"""MapScene: monta hexágonos, stargates e estrela do home.

Sinais emitidos para a janela: ativação e hover de sistema. O menu de contexto
(viewport) fica na View, que reencaminha por seus próprios sinais.

Cada sistema ocupa uma célula da grade hexagonal (`hex_layout`); a posição na
cena vem de `hex_center` com `styles.HEX_RADIUS`. Stargate entre vizinhos vira
a face comum acesa; entre não vizinhos, linha tracejada por baixo das células.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QTimer, Signal
from PySide6.QtWidgets import QGraphicsScene

from . import styles
from .data import MapData
from .hexgrid import hex_center, hex_distance, hex_layout
from .items import GateEdgeItem, GateFaceItem, HomeStarItem, SystemNodeItem
from .renderer import MODE_PROXIMIDADE, MapLayout, build_layout


class MapScene(QGraphicsScene):
    system_activated = Signal(int)
    system_hovered = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._nodes: dict[int, SystemNodeItem] = {}
        self._edges: list[GateEdgeItem | GateFaceItem] = []
        self._faces: list[GateFaceItem] = []
        self._dashes: list[GateEdgeItem] = []
        self._cells: dict[int, tuple[int, int]] = {}
        self._home_star: HomeStarItem | None = None
        self._layout: MapLayout | None = None
        self._zoom = 1.0
        self._reduced_motion = False
        self._mode: str = MODE_PROXIMIDADE
        self._max_jumps: int = 5
        self._static_pulse_timer = QTimer(self)
        self._static_pulse_timer.setSingleShot(True)
        self._static_pulse_timer.timeout.connect(self._clear_static_pulse)
        self._static_pulse_system: int | None = None

        self.setBackgroundBrush(_background_color())

    # ------------------------------------------------------------------ #
    # Construção                                                          #
    # ------------------------------------------------------------------ #

    def rebuild(self, data: MapData, layout: MapLayout | None = None) -> MapLayout:
        """Reconstrói a cena para os dados e modo dados.

        A disposição hexagonal é calculada uma vez (determinística) e os itens
        nascem já no centro da célula; o `sceneRect` cobre os hexágonos
        inteiros com uma folga de um raio.
        """
        self.clear()
        self._nodes.clear()
        self._edges.clear()
        self._faces.clear()
        self._dashes.clear()
        self._cells.clear()
        self._home_star = None

        if layout is None:
            layout = build_layout(
                data.systems,
                data.gates,
                data.home_id,
                mode=self._mode,
                max_jumps=self._max_jumps,
            )

        self._layout = layout
        cells = hex_layout(layout)
        self._cells = cells
        positions = {
            system_id: hex_center(cell, styles.HEX_RADIUS)
            for system_id, cell in cells.items()
        }

        for edge in layout.edges:
            source = positions.get(edge.from_system)
            target = positions.get(edge.to_system)
            cell_a = cells.get(edge.from_system)
            cell_b = cells.get(edge.to_system)
            if source is None or target is None or cell_a is None or cell_b is None:
                continue
            if hex_distance(cell_a, cell_b) == 1:
                start, end = _face_endpoints(source, target)
                item = GateFaceItem(edge.from_system, edge.to_system, start, end)
                self._faces.append(item)
            else:
                item = GateEdgeItem(
                    edge.from_system,
                    edge.to_system,
                    QPointF(*source),
                    QPointF(*target),
                )
                self._dashes.append(item)
            item.set_zoom(self._zoom)
            self.addItem(item)
            self._edges.append(item)

        for node in layout.nodes:
            cell = cells.get(node.system_id)
            if cell is None:
                continue
            item = SystemNodeItem(node, cell)
            item.set_zoom(self._zoom)
            item.activated.connect(self.system_activated)
            item.hovered.connect(self.system_hovered)
            self.addItem(item)
            self._nodes[node.system_id] = item

        home_item = self._nodes.get(layout.home_id)
        if home_item is not None:
            # filha do nó: acompanha o hexágono; não aceita clique nem hover
            self._home_star = HomeStarItem(parent=home_item)
            self._home_star.setPos(0.0, styles.HEX_HOME_STAR_Y)

        self._update_scene_rect(positions)
        return layout

    def _update_scene_rect(self, positions: dict[int, tuple[float, float]]) -> None:
        if not positions:
            self.setSceneRect(0.0, 0.0, 0.0, 0.0)
            return
        xs = [x for x, _ in positions.values()]
        ys = [y for _, y in positions.values()]
        margin = styles.HEX_RADIUS
        self.setSceneRect(
            min(xs) - margin,
            min(ys) - margin,
            max(xs) - min(xs) + margin * 2.0,
            max(ys) - min(ys) + margin * 2.0,
        )

    def set_mode(self, mode: str, data: MapData, max_jumps: int) -> MapLayout:
        """Alterna entre proximidade e região (recalcula o layout)."""
        self._mode = mode
        self._max_jumps = max_jumps
        return self.rebuild(
            data,
            build_layout(
                data.systems, data.gates, data.home_id, mode=mode, max_jumps=max_jumps
            ),
        )

    # ------------------------------------------------------------------ #
    # Estado visual                                                       #
    # ------------------------------------------------------------------ #

    def drawBackground(self, painter, rect) -> None:  # noqa: N802 (API do Qt)
        """Fundo marinho com grade ciano bem fraca (visual da faixa de radar)."""
        super().drawBackground(painter, rect)
        step = styles.GRID_STEP
        if self._zoom * step < 24:   # grade densa demais afastado: some
            return
        painter.save()
        painter.setPen(_grid_pen())
        left = int(rect.left() // step) * step
        top = int(rect.top() // step) * step
        x = left
        while x <= rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += step
        y = top
        while y <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += step
        painter.restore()

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        for edge in self._edges:
            edge.set_zoom(zoom)
        for node in self._nodes.values():
            node.set_zoom(zoom)

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = enabled
        if enabled:
            self._clear_static_pulse()

    @property
    def layout(self) -> MapLayout | None:
        return self._layout

    @property
    def cells(self) -> dict[int, tuple[int, int]]:
        """Célula axial de cada sistema visível (cópia; testes e depuração)."""
        return dict(self._cells)

    def node_item(self, system_id: int) -> SystemNodeItem | None:
        return self._nodes.get(system_id)

    @property
    def node_count(self) -> int:
        return len(self._nodes)

    @property
    def edge_count(self) -> int:
        return len(self._edges)

    @property
    def face_count(self) -> int:
        """Stargates entre vizinhos: faces acesas."""
        return len(self._faces)

    @property
    def dashed_count(self) -> int:
        """Stargates entre não vizinhos: linhas tracejadas."""
        return len(self._dashes)

    # ------------------------------------------------------------------ #
    # Seleção                                                             #
    # ------------------------------------------------------------------ #

    def select(self, system_id: int | None) -> None:
        """Seleção única (mapa ou lista de eventos)."""
        for item in self._nodes.values():
            item.setSelected(item.system_id == system_id)

    # ------------------------------------------------------------------ #
    # Pulso                                                               #
    # ------------------------------------------------------------------ #

    def pulse(self, system_id: int, duration_ms: int = styles.PULSE_DURATION_MS) -> bool:
        """Pulso curto no nó; False se o nó não está visível neste layout."""
        item = self._nodes.get(system_id)
        if item is None:
            return False

        if self._reduced_motion:
            # sem animação: anel estático por um tempo, depois volta ao normal
            item.set_pulse_level(0.65)
            self._static_pulse_system = system_id
            self._static_pulse_timer.start(styles.PULSE_STATIC_DURATION_MS)
            return True

        item.start_pulse(duration_ms)
        return True

    def _clear_static_pulse(self) -> None:
        if self._static_pulse_system is not None:
            item = self._nodes.get(self._static_pulse_system)
            if item is not None:
                item.stop_pulse()
        self._static_pulse_system = None


def _face_endpoints(
    a: tuple[float, float], b: tuple[float, float]
) -> tuple[QPointF, QPointF]:
    """Segmento da face comum entre dois hexágonos vizinhos (comprimento R)."""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length = math.hypot(dx, dy)
    if length <= 0.0:  # pragma: no cover - duas células nunca coincidem
        return QPointF(*a), QPointF(*b)
    ux, uy = dx / length, dy / length
    mid_x = (a[0] + b[0]) / 2.0
    mid_y = (a[1] + b[1]) / 2.0
    half = styles.HEX_RADIUS / 2.0
    perp_x, perp_y = -uy * half, ux * half
    return (
        QPointF(mid_x - perp_x, mid_y - perp_y),
        QPointF(mid_x + perp_x, mid_y + perp_y),
    )


def _grid_pen():
    from PySide6.QtGui import QColor, QPen

    pen = QPen(QColor(*styles.with_alpha(styles.COLOR_GRID, 14)))
    pen.setCosmetic(True)
    pen.setWidthF(1.0)
    return pen


def _background_color():
    from PySide6.QtGui import QColor

    return QColor(*styles.COLOR_BACKGROUND)
