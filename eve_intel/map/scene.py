"""MapScene: monta nós/arestas/estrela do home e gerencia pulso, seleção e LOD.

Sinais emitidos para a janela: ativação e hover de sistema. O menu de contexto
(viewport) fica na View, que reencaminha por seus próprios sinais.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QTimer, Signal
from PySide6.QtWidgets import QGraphicsScene

from . import styles
from .data import MapData
from .items import GateEdgeItem, HomeStarItem, SystemLabelItem, SystemNodeItem
from .labels import LabelBox, place_labels
from .renderer import MODE_PROXIMIDADE, MapLayout, build_layout, project_display


class MapScene(QGraphicsScene):
    system_activated = Signal(int)
    system_hovered = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._nodes: dict[int, SystemNodeItem] = {}
        self._edges: list[GateEdgeItem] = []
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

        O layout recebido (ou construído) é projetado para o espaço de exibição
        antes de criar os itens: raio de nó e hit-test vivem em unidades de
        cena fixas, independentes da escala arbitrária do SDE.
        """
        self.clear()
        self._nodes.clear()
        self._edges.clear()
        self._home_star = None

        if layout is None:
            layout = build_layout(
                data.systems,
                data.gates,
                data.home_id,
                mode=self._mode,
                max_jumps=self._max_jumps,
            )

        layout = project_display(layout)
        self._layout = layout

        for edge in layout.edges:
            source = layout.node(edge.from_system)
            target = layout.node(edge.to_system)
            if source is None or target is None:
                continue
            item = GateEdgeItem(
                edge.from_system,
                edge.to_system,
                QPointF(source.x, source.y),
                QPointF(target.x, target.y),
            )
            item.set_zoom(self._zoom)
            self.addItem(item)
            self._edges.append(item)

        for node in layout.nodes:
            item = SystemNodeItem(node)
            item.set_zoom(self._zoom)
            item.activated.connect(self.system_activated)
            item.hovered.connect(self.system_hovered)
            self.addItem(item)
            self._nodes[node.system_id] = item
            label = SystemLabelItem(item)
            item.label = label
            self.addItem(label)

        home_item = self._nodes.get(layout.home_id)
        if home_item is not None:
            # filha do nó: acompanha o home no pan/zoom (tamanho de tela fixo)
            self._home_star = HomeStarItem(parent=home_item)
            radius = styles.node_radius(1.0, is_home=True)
            self._home_star.setPos(0.0, -(radius + styles.HOME_STAR_SIZE * 0.35))

        self.setSceneRect(layout.bounds.min_x, layout.bounds.min_y,
                          layout.bounds.width, layout.bounds.height)
        self._place_labels()
        return layout

    def _place_labels(self) -> None:
        """Rótulos sem colisão para o zoom atual (home e mais próximos primeiro)."""
        boxes = []
        for item in self._nodes.values():
            label = item.label
            if label is None:
                continue
            distance = item.distance if item.distance is not None else 10_000
            boxes.append(LabelBox(
                key=item.system_id,
                x=item.pos().x(),
                y=item.pos().y(),
                width_px=label.width_px,
                height_px=label.height_px,
                offset_px=label.offset_px(self._zoom),
                node_radius=item._radius(),
                priority=(0 if item.is_home else 1, distance, item.system_name),
                forced=item.is_home,
            ))
        sides = place_labels(boxes, self._zoom)
        for item in self._nodes.values():
            if item.label is not None:
                item.label.apply(sides.get(item.system_id), self._zoom)

    def label_side(self, system_id: int) -> str | None:
        """Lado do rótulo (None = oculto por falta de espaço) — testes e depuração."""
        item = self._nodes.get(system_id)
        if item is None or item.label is None or not item.label.placed:
            return None
        return item.label.side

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
        self._place_labels()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = enabled
        if enabled:
            self._clear_static_pulse()

    @property
    def layout(self) -> MapLayout | None:
        return self._layout

    def node_item(self, system_id: int) -> SystemNodeItem | None:
        return self._nodes.get(system_id)

    @property
    def node_count(self) -> int:
        return len(self._nodes)

    @property
    def edge_count(self) -> int:
        return len(self._edges)

    # ------------------------------------------------------------------ #
    # Seleção                                                             #
    # ------------------------------------------------------------------ #

    def select(self, system_id: int | None) -> None:
        """Seleção única (mapa ou lista de eventos); o rótulo do escolhido sempre aparece."""
        for item in self._nodes.values():
            chosen = item.system_id == system_id
            item.setSelected(chosen)
            if item.label is not None:
                item.label.set_highlight(chosen)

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


def _grid_pen():
    from PySide6.QtGui import QColor, QPen

    pen = QPen(QColor(*styles.with_alpha(styles.COLOR_GRID, 14)))
    pen.setCosmetic(True)
    pen.setWidthF(1.0)
    return pen


def _background_color():
    from PySide6.QtGui import QColor

    return QColor(*styles.COLOR_BACKGROUND)
