"""MapView: zoom na roda (centrado no cursor), pan por arrasto e menu de contexto.

Sinais (`set_home_requested`, `open_in_dotlan_requested`, `copy_name_requested`)
são reencaminhados à janela, que conhece prefs, banco e clipboard.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QGraphicsView, QMenu

from . import styles
from .items import SystemNodeItem
from .scene import MapScene

FIT_MARGIN = 0.05   # folga nas bordas do enquadramento (nós e rótulos inteiros)


class MapView(QGraphicsView):
    set_home_requested = Signal(int)
    open_in_dotlan_requested = Signal(int)
    copy_name_requested = Signal(int)

    def __init__(self, scene: MapScene, parent=None) -> None:
        super().__init__(scene, parent)
        self._map_scene = scene
        self._zoom = 1.0
        # reenquadra sozinho ao mudar de tamanho até o usuário dar zoom/arrastar
        # (o 1º fit roda antes de a janela aparecer, com a área ainda minúscula)
        self.auto_fit = True

        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setOptimizationFlag(
            QGraphicsView.OptimizationFlag.DontSavePainterState, True
        )
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    # ------------------------------------------------------------------ #
    # Zoom                                                                #
    # ------------------------------------------------------------------ #

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float, absolute: bool = False) -> None:
        """Aplica ``zoom`` como fator (ou valor absoluto com ``absolute=True``)."""
        target = styles.clamp_zoom(zoom if absolute else self._zoom * zoom)
        if abs(target - self._zoom) < 1e-9:
            return
        factor = target / self._zoom
        self._zoom = target
        self.scale(factor, factor)
        self._map_scene.set_zoom(self._zoom)

    def zoom_in(self) -> None:
        self.auto_fit = False
        self.set_zoom(1.25)

    def zoom_out(self) -> None:
        self.auto_fit = False
        self.set_zoom(1.0 / 1.25)

    def reset_zoom(self) -> None:
        self.set_zoom(1.0, absolute=True)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.angleDelta().x()
        if delta == 0:
            return
        # ZOOM_WHEEL_FACTOR já é o passo por clique (120); deltas fracionários
        # (touchpad) entram proporcionalmente.
        factor = styles.ZOOM_WHEEL_FACTOR ** (delta / 120.0)
        self.auto_fit = False
        self.set_zoom(factor)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.auto_fit = False   # arrasto/pan: respeita o enquadramento do usuário
        super().mousePressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit_to_bounds()

    # ------------------------------------------------------------------ #
    # Enquadramento                                                       #
    # ------------------------------------------------------------------ #

    def fit_to_bounds(self) -> None:
        """Enquadra o conteúdo, sem reduzir abaixo do zoom legível.

        Se o mapa não couber em ``MIN_FIT_ZOOM``, mantém esse piso e centraliza
        no home (o usuário arrasta ou usa a roda; o zoom manual continua indo
        até ``MIN_ZOOM``).
        """
        rect = self._map_scene.sceneRect()
        if rect.isNull():
            return
        self.auto_fit = True
        margin = max(rect.width(), rect.height()) * FIT_MARGIN
        self.resetTransform()
        self.fitInView(
            rect.adjusted(-margin, -margin, margin, margin),
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        scale = self.transform().m11()  # zoom efetivo aplicado pelo fit
        if scale < styles.MIN_FIT_ZOOM:
            self.resetTransform()
            self.scale(styles.MIN_FIT_ZOOM, styles.MIN_FIT_ZOOM)
            self._zoom = styles.MIN_FIT_ZOOM
            home = self._home_scene_pos()
            if home is not None:
                self.centerOn(home)
        else:
            self._zoom = styles.clamp_zoom(scale) if scale > 0 else 1.0
        self._map_scene.set_zoom(self._zoom)

    def _home_scene_pos(self) -> QPointF | None:
        layout = self._map_scene.layout
        if layout is None:
            return None
        item = self._map_scene.node_item(layout.home_id)
        return item.scenePos() if item is not None else None

    # ------------------------------------------------------------------ #
    # Menu de contexto                                                    #
    # ------------------------------------------------------------------ #

    def contextMenuEvent(self, event) -> None:
        item = self._node_item_at(event.pos())
        if item is None:
            super().contextMenuEvent(event)
            return
        menu = self._build_node_menu(item)
        menu.exec(event.globalPos())

    def _build_node_menu(self, item) -> QMenu:
        """Menu de contexto do nó (separado para ser testável sem event loop)."""
        menu = QMenu(self)
        set_home = QAction("Definir como home", self)
        set_home.triggered.connect(
            lambda: self.set_home_requested.emit(item.system_id)
        )
        dotlan = QAction("Abrir no DOTLAN", self)
        dotlan.triggered.connect(
            lambda: self.open_in_dotlan_requested.emit(item.system_id)
        )
        copy_name = QAction("Copiar nome do sistema", self)
        copy_name.triggered.connect(
            lambda: self.copy_name_requested.emit(item.system_id)
        )
        menu.addActions([set_home, dotlan, copy_name])
        return menu

    def _node_item_at(self, pos):
        """Nó sob um ponto da **viewport** (`event.pos()` do contexto/clique).

        Resolve pela cena (`mapToScene` + hit-test): imune à diferença entre
        coordenadas de frame e de viewport que `itemAt` puro exige acertar —
        um item filho do nó (se houver) sobe para o nó.
        """
        scene = self.scene()
        if scene is None:
            return None
        for item in scene.items(self.mapToScene(pos)):
            if isinstance(item, SystemNodeItem):
                return item
            parent = item.parentItem() if item is not None else None
            if isinstance(parent, SystemNodeItem):
                return parent
        return None
