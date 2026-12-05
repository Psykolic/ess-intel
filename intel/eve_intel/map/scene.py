"""MapScene: monta as caixas dos sistemas e as linhas retas de stargate.

Sinais emitidos para a janela: ativação e hover de sistema. O menu de contexto
(viewport) fica na View, que reencaminha por seus próprios sinais.

Cada sistema ocupa uma caixa `BOX_W` × `BOX_H` centrada em `box_layout`. Um
stargate vira uma linha reta fina entre os centros, por baixo das caixas. O
fundo é liso (`COLOR_BACKGROUND`), sem grade nem céu estrelado.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QTimer, Signal
from PySide6.QtWidgets import QGraphicsScene

from . import styles
from .boxlayout import BOX_H, BOX_W, box_layout
from .data import MapData
from .items import GateEdgeItem, SystemNodeItem
from .renderer import MODE_PROXIMIDADE, MapLayout, build_layout


class MapScene(QGraphicsScene):
    system_activated = Signal(int)
    system_hovered = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._nodes: dict[int, SystemNodeItem] = {}
        self._edges: list[GateEdgeItem] = []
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

        A disposição em caixas é calculada uma vez (determinística) e os itens
        nascem já no centro da caixa; o `sceneRect` cobre as caixas e o anel do
        pulso com uma folga.
        """
        self.clear()
        self._nodes.clear()
        self._edges.clear()

        if layout is None:
            layout = build_layout(
                data.systems,
                data.gates,
                data.home_id,
                mode=self._mode,
                max_jumps=self._max_jumps,
            )

        self._layout = layout
        positions = box_layout(layout)

        for edge in layout.edges:
            source = positions.get(edge.from_system)
            target = positions.get(edge.to_system)
            if source is None or target is None:
                continue
            item = GateEdgeItem(
                edge.from_system,
                edge.to_system,
                QPointF(*source),
                QPointF(*target),
            )
            item.set_zoom(self._zoom)
            self.addItem(item)
            self._edges.append(item)

        for node in layout.nodes:
            position = positions.get(node.system_id)
            if position is None:
                continue
            item = SystemNodeItem(node, position)
            item.set_zoom(self._zoom)
            item.activated.connect(self.system_activated)
            item.hovered.connect(self.system_hovered)
            self.addItem(item)
            self._nodes[node.system_id] = item

        self._update_scene_rect(positions)
        return layout

    def _update_scene_rect(self, positions: dict[int, tuple[float, float]]) -> None:
        if not positions:
            self.setSceneRect(0.0, 0.0, 0.0, 0.0)
            return
        xs = [x for x, _ in positions.values()]
        ys = [y for _, y in positions.values()]
        pulse = styles.BOX_PULSE_START + styles.BOX_PULSE_SPREAD
        margin_x = BOX_W / 2.0 + pulse + 2.0
        margin_y = BOX_H / 2.0 + pulse + 2.0
        self.setSceneRect(
            min(xs) - margin_x,
            min(ys) - margin_y,
            max(xs) - min(xs) + margin_x * 2.0,
            max(ys) - min(ys) + margin_y * 2.0,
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


def _background_color():
    from PySide6.QtGui import QColor

    return QColor(*styles.COLOR_BACKGROUND)
