"""Itens do mapa: hexágono de sistema, faces e tracejados de stargate, home.

Decisões de performance:
- o hexágono inteiro é um único item com `paint()` próprio (menos nós na cena,
  um único `boundingRect` e `shape()` = o próprio hexágono: clique, hover e
  menu do botão direito valem em qualquer ponto dele);
- `QGraphicsObject` para ter sinais sem wrapper;
- estrela do home com `ItemIgnoresTransformations` (tamanho de tela estável).

Itens desenhados por cima do hexágono (faces, tracejados e estrela do home)
não aceitam botão nem hover: o evento sempre cai no `SystemNodeItem` embaixo.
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
from .hexgrid import hex_center
from .renderer import LayoutNode


def hex_polygon(radius: float) -> QPolygonF:
    """Hexágono pointy-top centrado na origem (vértices a 30° + 60°·k)."""
    polygon = QPolygonF()
    for index in range(6):
        angle = math.radians(30.0 + 60.0 * index)
        polygon.append(QPointF(radius * math.cos(angle), radius * math.sin(angle)))
    return polygon


def star_polygon(size: float) -> QPolygonF:
    """Estrela de cinco pontas centrada na origem."""
    polygon = QPolygonF()
    inner = size * 0.42
    for index in range(10):
        angle = math.pi / 5.0 * index - math.pi / 2.0
        radius = size if index % 2 == 0 else inner
        polygon.append(QPointF(radius * math.cos(angle), radius * math.sin(angle)))
    return polygon


class SystemNodeItem(QGraphicsObject):
    """Sistema: o hexágono inteiro é a área do nó.

    Dentro dele: estrela (cor pela segurança), nome em unidades de cena e os
    jumps até o home. Seleção e hover realçam a borda; o pulso é um anel que
    cabe na célula (não é cortado pelo vizinho e não deixa rastro).
    """

    activated = Signal(int)
    hovered = Signal(int)

    def __init__(
        self,
        node: LayoutNode,
        cell: tuple[int, int] | None = None,
        parent: QGraphicsItem | None = None,
    ) -> None:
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
        self._radius = styles.HEX_RADIUS
        self._polygon = hex_polygon(self._radius)
        self._shape = QPainterPath()
        self._shape.addPolygon(self._polygon)
        self._shape.closeSubpath()
        self._star = star_polygon(styles.HEX_STAR_SIZE).translated(
            0.0, styles.HEX_STAR_Y
        )
        self._name_font = _scene_font(styles.HEX_NAME_FONT, bold=node.is_home)
        self._jumps_font = _scene_font(styles.HEX_JUMPS_FONT, bold=node.is_home)
        self._jumps = self._jumps_text()

        if cell is None:
            self.setPos(node.x, node.y)
        else:
            self.setPos(*hex_center(cell, styles.HEX_RADIUS))
        self.setZValue(styles.Z_NODE)
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setToolTip(self._tooltip_text())

        # cobre o hexágono e o pulso (que termina antes do vértice)
        margin = 4.0
        self._bounding = QRectF(
            -self._radius - margin,
            -self._radius - margin,
            (self._radius + margin) * 2.0,
            (self._radius + margin) * 2.0,
        )

    # ------------------------------------------------------------------ #
    # Geometria e pintura                                                 #
    # ------------------------------------------------------------------ #

    def boundingRect(self) -> QRectF:
        return self._bounding

    def shape(self) -> QPainterPath:
        return self._shape

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not styles.show_nodes(self._zoom):
            return

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor(*styles.COLOR_CELL_BORDER), 1.0))
        painter.setBrush(QColor(*styles.COLOR_CELL))
        painter.drawPolygon(self._polygon)

        self._paint_star(painter)

        # pulso: anel que expande e some (nível 1 → 0), sempre dentro da célula
        if self._pulse_level > 0.0:
            ring_radius = styles.HEX_STAR_SIZE + (
                styles.HEX_PULSE_MAX - styles.HEX_STAR_SIZE
            ) * self._pulse_level
            alpha = int(220 * self._pulse_level)
            pen = QPen(QColor(*styles.with_alpha(styles.COLOR_PULSE_RING, alpha)))
            pen.setWidthF(1.8)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0.0, 0.0), ring_radius, ring_radius)

        self._paint_texts(painter)

        # borda de seleção/hover por último, acima do preenchimento
        if self.isSelected():
            pen = QPen(QColor(*styles.COLOR_SELECT_RING))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(self._polygon)
        elif self._hover:
            pen = QPen(QColor(*styles.COLOR_HOVER_RING))
            pen.setWidthF(1.6)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(self._polygon)

    def _paint_star(self, painter: QPainter) -> None:
        color = QColor(*styles.security_color(self.security))
        if self.distance is None and not self.is_home:
            color = QColor(*styles.COLOR_UNREACHABLE)
        painter.save()
        painter.setClipPath(self._shape)   # brilho não vaza para o hexágono vizinho
        painter.setPen(Qt.PenStyle.NoPen)
        glow = QRadialGradient(QPointF(0.0, styles.HEX_STAR_Y), styles.HEX_STAR_SIZE * 2.4)
        inner = QColor(color)
        inner.setAlpha(90)
        outer = QColor(color)
        outer.setAlpha(0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        painter.setBrush(glow)
        painter.drawEllipse(
            QPointF(0.0, styles.HEX_STAR_Y),
            styles.HEX_STAR_SIZE * 2.4,
            styles.HEX_STAR_SIZE * 2.4,
        )
        painter.setBrush(color)
        painter.drawPolygon(self._star)
        painter.restore()

    def _paint_texts(self, painter: QPainter) -> None:
        name_color = (
            QColor(*styles.COLOR_HOME) if self.is_home else QColor(255, 255, 255)
        )
        _draw_outlined_text(
            painter,
            self.system_name,
            styles.HEX_NAME_Y,
            self._name_font,
            name_color,
            styles.HEX_TEXT_WIDTH,
        )
        jumps_color = QColor(
            *(styles.COLOR_HOME if self.is_home else styles.COLOR_LABEL_JUMPS)
        )
        _draw_outlined_text(
            painter,
            self._jumps,
            styles.HEX_JUMPS_Y,
            self._jumps_font,
            jumps_color,
            styles.HEX_TEXT_WIDTH,
        )

    def _jumps_text(self) -> str:
        if self.distance is None:
            return "?"
        if self.is_home:
            return "home"
        return f"{self.distance}j"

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
        self.update()
        self.hovered.emit(self.system_id)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.system_id)
        super().mousePressEvent(event)


def _scene_font(pixel_size: int, *, bold: bool = False) -> QFont:
    font = QFont()
    font.setPixelSize(pixel_size)
    font.setBold(bold)
    return font


def _draw_outlined_text(
    painter: QPainter,
    text: str,
    center_y: float,
    font: QFont,
    color: QColor,
    max_width: float,
) -> None:
    """Texto centralizado, branco com contorno escuro (legível sobre tudo)."""
    metrics = QFontMetricsF(font)
    text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max_width)
    if not text:
        return
    width = metrics.horizontalAdvance(text)
    baseline = center_y + (metrics.ascent() - metrics.descent()) / 2.0
    path = QPainterPath()
    path.addText(QPointF(-width / 2.0, baseline), font, text)

    outline = QPen(QColor(0, 0, 0, 210))
    outline.setWidthF(3.0)
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(outline)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)


class GateEdgeItem(QGraphicsLineItem):
    """Stargate entre sistemas que **não** são vizinhos na grade: tracejado.

    Fica abaixo das células: o trecho que cruzaria o hexágono (e o nome) fica
    escondido pelo preenchimento, então o nome continua legível.
    """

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
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([4.0, 4.0])
        pen.setWidthF(styles.EDGE_WIDTH)
        self.setPen(pen)
        self.setZValue(styles.Z_DASH)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setAcceptHoverEvents(False)
        self.setFlag(QGraphicsItem.ItemIsSelectable, False)

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        pen = self.pen()
        pen.setWidthF(styles.edge_width(zoom))
        self.setPen(pen)


class GateFaceItem(QGraphicsLineItem):
    """Face comum acesa entre dois hexágonos vizinhos ligados por stargate."""

    def __init__(
        self,
        from_id: int,
        to_id: int,
        start: QPointF,
        end: QPointF,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(QLineF(start, end), parent)
        self.from_id = from_id
        self.to_id = to_id
        pen = QPen(QColor(*styles.COLOR_GATE_FACE))
        pen.setWidthF(styles.GATE_FACE_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)
        self.setZValue(styles.Z_FACE)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setAcceptHoverEvents(False)
        self.setFlag(QGraphicsItem.ItemIsSelectable, False)

    def set_zoom(self, zoom: float) -> None:  # interface comum com as arestas
        return


class HomeStarItem(QGraphicsObject):
    """Estrela dourada que marca o home (filha do nó, não rouba o clique)."""

    def __init__(self, size: float = styles.HEX_HOME_STAR_SIZE, parent=None) -> None:
        super().__init__(parent)
        self._size = size
        self._star = star_polygon(size)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setAcceptHoverEvents(False)
        self.setZValue(styles.Z_HOME_STAR)

    def boundingRect(self) -> QRectF:
        return QRectF(-self._size, -self._size, self._size * 2, self._size * 2)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(*styles.COLOR_HOME))
        painter.drawPolygon(self._star)
