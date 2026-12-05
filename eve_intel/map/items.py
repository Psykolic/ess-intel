"""Itens do mapa: nó de sistema (com pulso), gate e estrela do home.

Decisões de performance:
- item próprio com `paint()` em vez de composição de primitivas (menos nós na
  cena, um único boundingRect, cache desabilitado só durante animação);
- `QGraphicsObject` para ter sinais sem wrapper;
- estrela do home com `ItemIgnoresTransformations` (tamanho de tela estável).
"""

from __future__ import annotations

import math

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QLineF,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsLineItem, QGraphicsObject

from . import styles
from .renderer import LayoutNode


class SystemNodeItem(QGraphicsObject):
    """Nó de sistema: círculo colorido por segurança + anel de pulso/seleção."""

    activated = Signal(int)
    hovered = Signal(int)

    def __init__(self, node: LayoutNode, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.system_id = node.system_id
        self.system_name = node.name
        self.region_id = node.region_id
        self.region_name = node.region_name
        self.security = node.security
        self.distance = node.distance
        self.is_home = node.is_home

        self._zoom = 1.0
        self._pulse_level = 0.0
        self._hover = False
        self._animation: QPropertyAnimation | None = None

        self.setPos(node.x, node.y)
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setToolTip(self._tooltip_text())

        self.label: SystemLabelItem | None = None   # camada de rótulos (scene)
        margin = styles.PULSE_RING_MAX + 4.0
        self._bounding = QRectF(-margin, -margin, margin * 2, margin * 2)

    # ------------------------------------------------------------------ #
    # Geometria e pintura                                                 #
    # ------------------------------------------------------------------ #

    def _radius(self) -> float:
        return styles.node_radius(self._zoom, is_home=self.is_home)

    def boundingRect(self) -> QRectF:
        return self._bounding

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        radius = self._radius() + 4.0
        path.addEllipse(QPointF(0.0, 0.0), radius, radius)
        return path

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not styles.show_nodes(self._zoom):
            return

        radius = self._radius()
        color = QColor(*styles.security_color(self.security))
        if self.distance is None and not self.is_home:
            color = QColor(*styles.COLOR_UNREACHABLE)

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        # brilho suave em volta do nó
        glow = QRadialGradient(QPointF(0.0, 0.0), radius * 2.4)
        inner = QColor(color)
        inner.setAlpha(90)
        outer = QColor(color)
        outer.setAlpha(0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0.0, 0.0), radius * 2.4, radius * 2.4)
        painter.setBrush(color)
        painter.setPen(QPen(QColor(255, 255, 255, 120), 0.8))
        painter.drawEllipse(QPointF(0.0, 0.0), radius, radius)
        painter.setPen(Qt.PenStyle.NoPen)

        # anel de seleção
        if self.isSelected():
            pen = QPen(QColor(*styles.COLOR_SELECT_RING))
            pen.setWidthF(1.6)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(
                QPointF(0.0, 0.0), radius + 2.6, radius + 2.6
            )

        # anel de hover
        if self._hover:
            pen = QPen(QColor(*styles.COLOR_HOVER_RING))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0.0, 0.0), radius + 4.5, radius + 4.5)

        # pulso: anel que expande e some (nível 1 → 0)
        if self._pulse_level > 0.0:
            ring_radius = radius + (styles.PULSE_RING_MAX - radius) * self._pulse_level
            alpha = int(220 * self._pulse_level)
            pen = QPen(QColor(*styles.with_alpha(styles.COLOR_PULSE_RING, alpha)))
            pen.setWidthF(1.8)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0.0, 0.0), ring_radius, ring_radius)


    # ------------------------------------------------------------------ #
    # Zoom (LOD)                                                          #
    # ------------------------------------------------------------------ #

    def set_zoom(self, zoom: float) -> None:
        if abs(zoom - self._zoom) < 1e-6:
            return
        self._zoom = zoom
        self.update()

    # ------------------------------------------------------------------ #
    # Pulso                                                               #
    # ------------------------------------------------------------------ #

    @property
    def pulse_level(self) -> float:
        return self._pulse_level

    def set_pulse_level(self, level: float) -> None:
        self._pulse_level = max(0.0, min(1.0, float(level)))
        self.update()

    # Property real (Qt) usada pelo QPropertyAnimation
    pulseLevel = Property(float, lambda self: self._pulse_level, set_pulse_level)

    def start_pulse(self, duration_ms: int = styles.PULSE_DURATION_MS) -> None:
        """Anel que expande e desvanece (movimento reduzido: ver scene)."""
        # Uma animação por nó, reaproveitada. Com DeleteWhenStopped o Qt
        # apagava o objeto C++ ao fim do pulso e o próximo pulso no mesmo
        # sistema chamava stop() num objeto morto (RuntimeError), o que
        # abortava o refresh do feed e fazia o mapa pulsar sem parar.
        if self._animation is None:
            self._animation = QPropertyAnimation(self, b"pulseLevel", self)
            self._animation.setStartValue(1.0)
            self._animation.setEndValue(0.0)
            self._animation.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._animation.stop()
        self._animation.setDuration(max(120, int(duration_ms)))
        self._animation.start()

    def stop_pulse(self) -> None:
        if self._animation is not None:
            self._animation.stop()
        self.set_pulse_level(0.0)

    # ------------------------------------------------------------------ #
    # Interação                                                           #
    # ------------------------------------------------------------------ #

    def _tooltip_text(self) -> str:
        distance = "sem rota" if self.distance is None else f"{self.distance} jumps"
        security = "?" if self.security is None else f"{self.security:.1f}"
        return (
            f"{self.system_name}\n"
            f"região: {self.region_name or self.region_id}\n"
            f"segurança: {security}\n"
            f"home: {distance}"
        )

    def hoverEnterEvent(self, event) -> None:
        self._hover = True
        if self.label is not None:
            self.label.set_highlight(True)
        self.update()
        self.hovered.emit(self.system_id)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hover = False
        if self.label is not None:
            self.label.set_highlight(self.isSelected())
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.system_id)
        super().mousePressEvent(event)


class SystemLabelItem(QGraphicsItem):
    """Rótulo do nó numa camada acima dos nós, em pixels de tela.

    `ItemIgnoresTransformations`: tamanho constante em qualquer zoom; o lado
    (direita/esquerda/cima/baixo) vem de `labels.place_labels`. Fundo escuro
    translúcido: as linhas de gate passam por trás do nome. Sem lado livre o
    rótulo fica oculto — mas aparece no hover e na seleção.
    """

    def __init__(self, node: SystemNodeItem) -> None:
        super().__init__()
        self.node = node
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(5.0)
        self.setPos(node.pos())
        self.side: str | None = "right"
        self.placed = True
        self._highlight = False
        self._zoom_visible = True
        self._font = _label_font(node.is_home)
        self._name = node.system_name
        self._jumps = "" if node.distance is None else f" · {node.distance}j"
        metrics = QFontMetricsF(self._font)
        self.width_px = min(
            metrics.horizontalAdvance(self._name) + metrics.horizontalAdvance(self._jumps) + 8.0,
            float(styles.LABEL_MAX_PX),
        )
        self.height_px = float(styles.LABEL_HOME_PX if node.is_home else styles.LABEL_PX) + 6.0

    def offset_px(self, zoom: float) -> float:
        """Do centro do nó à borda do rótulo (home: depois da estrela)."""
        radius_px = self.node._radius() * zoom
        if self.node.is_home:
            radius_px = max(radius_px, styles.HOME_STAR_SIZE)
        return radius_px + styles.LABEL_GAP_PX

    def apply(self, side: str | None, zoom: float) -> None:
        self.prepareGeometryChange()
        self.placed = side is not None
        self.side = side or "right"
        self._offset = self.offset_px(zoom)
        self._zoom_visible = styles.show_labels(zoom)
        self._sync_visibility()

    def set_highlight(self, on: bool) -> None:
        self._highlight = on
        self._sync_visibility()
        self.update()

    def _sync_visibility(self) -> None:
        self.setVisible(self._zoom_visible and (self.placed or self._highlight))

    def _rect(self) -> QRectF:
        w, h = self.width_px, self.height_px
        off = getattr(self, "_offset", styles.LABEL_GAP_PX + 6.0)
        if self.side == "left":
            return QRectF(-off - w, -h / 2, w, h)
        if self.side == "top":
            return QRectF(-w / 2, -off - h, w, h)
        if self.side == "bottom":
            return QRectF(-w / 2, off, w, h)
        return QRectF(off, -h / 2, w, h)

    def boundingRect(self) -> QRectF:
        return self._rect().adjusted(-1, -1, 1, 1)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self._rect()
        back = QColor(*styles.COLOR_LABEL_BACK)
        back.setAlpha(225 if self._highlight else 200)
        painter.setPen(QPen(QColor(*styles.with_alpha(styles.COLOR_HOVER_RING, 150)), 1.0)
                       if self._highlight else Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(rect, 3.0, 3.0)

        painter.setFont(self._font)
        metrics = QFontMetricsF(self._font)
        if self.node.is_home:
            name_color = QColor(*styles.COLOR_HOME)
        elif self._highlight:
            name_color = QColor(*styles.COLOR_LABEL)
        else:
            name_color = QColor(*styles.COLOR_LABEL_DIM)
        text_rect = rect.adjusted(4.0, 0.0, -4.0, 0.0)
        name = metrics.elidedText(self._name, Qt.TextElideMode.ElideRight,
                                  text_rect.width() - metrics.horizontalAdvance(self._jumps))
        align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        painter.setPen(name_color)
        painter.drawText(text_rect, align, name)
        if self._jumps:
            jumps = QColor(*styles.COLOR_LABEL_JUMPS)
            jumps.setAlpha(200)
            painter.setPen(jumps)
            painter.drawText(text_rect.adjusted(metrics.horizontalAdvance(name), 0, 0, 0),
                             align, self._jumps)


def _label_font(is_home: bool) -> QFont:
    font = QFont()
    font.setPixelSize(styles.LABEL_HOME_PX if is_home else styles.LABEL_PX)
    font.setBold(is_home)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
    return font


class GateEdgeItem(QGraphicsLineItem):
    """Ligação permanente entre dois sistemas."""

    def __init__(
        self,
        from_id: int,
        to_id: int,
        from_pos: QPointF,
        to_pos: QPointF,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(QLineF(from_pos, to_pos), parent)
        self.from_id = from_id
        self.to_id = to_id
        self._zoom = 1.0
        pen = QPen(QColor(*styles.COLOR_EDGE))
        pen.setWidthF(styles.EDGE_WIDTH)
        self.setPen(pen)
        self.setZValue(-1.0)

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        pen = self.pen()
        pen.setWidthF(styles.edge_width(zoom))
        self.setPen(pen)


class HomeStarItem(QGraphicsObject):
    """Estrela que marca o home (tamanho de tela, ignora zoom)."""

    def __init__(self, size: float = styles.HOME_STAR_SIZE, parent=None) -> None:
        super().__init__(parent)
        self._size = size
        self._star = self._build_star(size)
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        self.setZValue(10.0)

    @staticmethod
    def _build_star(size: float) -> QPolygonF:
        polygon = QPolygonF()
        outer = size
        inner = size * 0.42
        points = 5
        for index in range(points * 2):
            angle = math.pi / points * index - math.pi / 2
            radius = outer if index % 2 == 0 else inner
            polygon.append(
                QPointF(radius * math.cos(angle), radius * math.sin(angle))
            )
        return polygon

    def boundingRect(self) -> QRectF:
        return QRectF(-self._size, -self._size, self._size * 2, self._size * 2)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(*styles.COLOR_HOME))
        painter.drawPolygon(self._star)
