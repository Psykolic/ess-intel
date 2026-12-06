"""MapView: zoom na roda (centrado no cursor), pan por arrasto e menu de contexto.

Sinais (`set_home_requested`, `open_in_dotlan_requested`, `copy_name_requested`)
são reencaminhados à janela, que conhece prefs, banco e clipboard.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QGraphicsView, QMenu

from . import styles
from .background import MapBackground
from .items import SystemNodeItem
from .scene import MapScene

FIT_MARGIN = 0.05   # folga nas bordas do enquadramento (nós e rótulos inteiros)
NEAR_PIXELS = 40.0  # alcance do clique/hover além da caixa, em px de tela


class MapView(QGraphicsView):
    set_home_requested = Signal(int)
    open_in_dotlan_requested = Signal(int)
    copy_name_requested = Signal(int)

    def __init__(self, scene: MapScene, parent=None) -> None:
        super().__init__(scene, parent)
        self._map_scene = scene
        self._background = MapBackground()
        self._zoom = 1.0
        # reenquadra sozinho ao mudar de tamanho até o usuário dar zoom/arrastar
        # (o 1º fit roda antes de a janela aparecer, com a área ainda minúscula)
        self.auto_fit = True

        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # o fundo é fixo em coordenadas de tela: um update parcial deixaria
        # rastro do fundo antigo ao arrastar, então repinta a viewport inteira
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.FullViewportUpdate
        )
        self.setOptimizationFlag(
            QGraphicsView.OptimizationFlag.DontSavePainterState, True
        )
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._hover_system_id: int | None = None
        self._press_pos = None

    # ------------------------------------------------------------------ #
    # Fundo                                                               #
    # ------------------------------------------------------------------ #

    def drawBackground(self, painter, rect) -> None:
        """Fundo em coordenadas de TELA, atrás de tudo.

        O pixmap estático (nebulosa, estrelas, hexágonos, vinheta) vem do
        cache por tamanho/dpr; pan e zoom só mudam a posição dos anéis.
        """
        painter.save()
        painter.resetTransform()
        viewport = self.viewport()
        home_scene = self._home_scene_pos()
        # viewportTransform é pura (não mexe na viewport durante o paint);
        # mapFromScene aqui dentro pode reentrar no paint e derrubar o Qt.
        home = (
            self.viewportTransform().map(home_scene)
            if home_scene is not None
            else None
        )
        self._background.paint(
            painter,
            QSize(viewport.width(), viewport.height()),
            viewport.devicePixelRatioF(),
            home,
        )
        painter.restore()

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
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        """Clique esquerdo: ativa o alvo uma única vez, só se não houve arrasto.

        O pan usa o mesmo botão; por isso a ativação fica no release e exige
        que o ponteiro tenha andado menos que ``startDragDistance``.
        """
        system_id = None
        if event.button() == Qt.MouseButton.LeftButton:
            press = self._press_pos
            self._press_pos = None
            if press is not None:
                moved = (event.position().toPoint() - press).manhattanLength()
                if moved < QApplication.startDragDistance():
                    item = self._node_item_at(event.position().toPoint())
                    if item is not None:
                        system_id = item.system_id
        super().mouseReleaseEvent(event)
        event.accept()
        if system_id is not None:
            self._map_scene.system_activated.emit(system_id)
        # o ScrollHandDrag restaura o cursor ao soltar; reaplica o alvo atual
        self._update_hover(event.position().toPoint())

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons():
            self._update_hover(event.position().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._clear_hover()
        super().leaveEvent(event)

    def viewportEvent(self, event) -> None:
        if event.type() == QEvent.Type.Leave:
            self._clear_hover()
        return super().viewportEvent(event)

    # ------------------------------------------------------------------ #
    # Hover (caixa sob o ponteiro ou sistema a até NEAR_PIXELS)           #
    # ------------------------------------------------------------------ #

    def _update_hover(self, pos) -> None:
        item = self._node_item_at(pos)
        new_id = item.system_id if item is not None else None
        if new_id == self._hover_system_id:
            if item is None:
                self._restore_cursor()
            else:
                item.set_hovered(True)
                self._set_target_cursor()
            return
        if self._hover_system_id is not None:
            self._set_item_hover(self._hover_system_id, False)
        self._hover_system_id = new_id
        if item is None:
            self._restore_cursor()
            return
        item.set_hovered(True)
        self._set_target_cursor()
        self._map_scene.system_hovered.emit(item.system_id)

    def _clear_hover(self) -> None:
        if self._hover_system_id is None:
            return
        self._set_item_hover(self._hover_system_id, False)
        self._hover_system_id = None
        self._restore_cursor()

    def _set_item_hover(self, system_id: int, hovered: bool) -> None:
        # resolve o item atual pelo id: um rebuild da cena troca os itens
        item = self._map_scene.node_item(system_id)
        if item is not None:
            item.set_hovered(hovered)

    def _set_target_cursor(self) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)

    def _restore_cursor(self) -> None:
        # ScrollHandDrag usa a mão aberta como cursor padrão da viewport
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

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
        """Nó alvo de um ponto da **viewport** (clique, hover ou contexto).

        Primeiro a caixa sob o ponteiro; se não houver, o sistema cuja caixa
        esteja a no máximo ``NEAR_PIXELS`` px de tela do ponteiro (distância ao
        retângulo, independente do zoom). Mais longe, ``None``.

        Resolve pela cena (`mapToScene` + hit-test): imune à diferença entre
        coordenadas de frame e de viewport que `itemAt` puro exige acertar —
        um item filho do nó (se houver) sobe para o nó.
        """
        scene = self.scene()
        if scene is None:
            return None
        scene_pos = self.mapToScene(pos)
        for item in scene.items(scene_pos):
            if isinstance(item, SystemNodeItem):
                return item
            parent = item.parentItem() if item is not None else None
            if isinstance(parent, SystemNodeItem):
                return parent
        return self._nearest_node_item(scene_pos)

    def _nearest_node_item(self, scene_pos: QPointF):
        """Nó com a caixa mais próxima, a até ``NEAR_PIXELS`` px de tela.

        A distância é medida ao retângulo da caixa e convertida para pixels
        pela escala atual da view, então o alcance não muda com o zoom.
        Empate é decidido pelo menor ``system_id`` (determinístico).
        """
        scale = abs(self.transform().m11())
        if scale <= 0.0:
            return None
        best_item = None
        best_key = None
        for item in self.scene().items():
            if not isinstance(item, SystemNodeItem):
                continue
            box = item.mapRectToScene(item.shape().boundingRect())
            dx = max(box.left() - scene_pos.x(), 0.0, scene_pos.x() - box.right())
            dy = max(box.top() - scene_pos.y(), 0.0, scene_pos.y() - box.bottom())
            distance_px = ((dx * dx + dy * dy) ** 0.5) * scale
            if distance_px > NEAR_PIXELS:
                continue
            key = (distance_px, item.system_id)
            if best_key is None or key < best_key:
                best_key = key
                best_item = item
        return best_item
