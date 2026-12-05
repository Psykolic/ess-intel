"""Itens do mapa: caixa de sistema e linhas retas de stargate.

Decisões de performance:
- a caixa inteira é um único item com `paint()` próprio (menos nós na cena,
  um único `boundingRect` e `shape()` = a própria caixa: clique, hover e menu
  do botão direito valem em qualquer ponto dela);
- `QGraphicsObject` para ter sinais sem wrapper;
- o pulso é um anel que expande em volta da caixa (sem item filho e sem
  deixar rastro), sempre coberto pelo `boundingRect`.

As linhas de stargate ficam por baixo das caixas e não aceitam botão nem
hover: o evento sempre cai no `SystemNodeItem`.
"""

from __future__ import annotations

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
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsLineItem, QGraphicsObject

from . import styles
from .boxlayout import BOX_H, BOX_W
from .renderer import LayoutNode


class SystemNodeItem(QGraphicsObject):
    """Sistema: a caixa inteira é a área do nó.

    Dentro dela: nome em negrito e, abaixo, os jumps até o home e a
    segurança. A borda usa a cor da segurança (dourada no home, cinza sem
    rota); seleção e hover realçam a borda. O pulso é um anel que expande em
    volta da caixa e some, sem deixar rastro.
    """

    activated = Signal(int)
    hovered = Signal(int)

    def __init__(
        self,
        node: LayoutNode,
        position: tuple[float, float] | None = None,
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
        self._box = QRectF(-BOX_W / 2.0, -BOX_H / 2.0, BOX_W, BOX_H)
        self._shape = QPainterPath()
        self._shape.addRoundedRect(
            self._box, styles.BOX_CORNER_RADIUS, styles.BOX_CORNER_RADIUS
        )
        self._name_font = _scene_font(styles.BOX_NAME_FONT, bold=True)
        self._jumps_font = _scene_font(styles.BOX_JUMPS_FONT)
        self._detail = self._detail_text()

        if position is None:
            self.setPos(node.x, node.y)
        else:
            self.setPos(*position)
        self.setZValue(styles.Z_NODE)
        # o hover do mapa é resolvido pela View (inclusive o sistema a até 40 px
        # da caixa); o item só recebe o estado já calculado.
        self.setAcceptHoverEvents(False)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setToolTip(self._tooltip_text())

        # cobre a caixa e o anel do pulso na sua maior abertura
        margin = styles.BOX_PULSE_START + styles.BOX_PULSE_SPREAD + 3.0
        self._bounding = QRectF(
            -BOX_W / 2.0 - margin,
            -BOX_H / 2.0 - margin,
            BOX_W + margin * 2.0,
            BOX_H + margin * 2.0,
        )

    # ------------------------------------------------------------------ #
    # Geometria e pintura                                                 #
    # ------------------------------------------------------------------ #

    def boundingRect(self) -> QRectF:
        return self._bounding

    def shape(self) -> QPainterPath:
        return self._shape

    def _border_color(self) -> QColor:
        """Cor da borda: seleção, hover, home, segurança ou cinza sem rota."""
        if self.isSelected():
            return QColor(*styles.COLOR_SELECT_RING)
        if self._hover:
            return QColor(*styles.COLOR_HOVER_RING)
        if self.is_home:
            return QColor(*styles.COLOR_HOME)
        if self.distance is None:
            return QColor(*styles.COLOR_UNREACHABLE)
        return QColor(*styles.security_color(self.security))

    def _border_width(self) -> float:
        if self.isSelected():
            return styles.BOX_SELECT_WIDTH
        if self._hover:
            return styles.BOX_HOVER_WIDTH
        if self.is_home:
            return styles.BOX_HOME_BORDER_WIDTH
        return styles.BOX_BORDER_WIDTH

    def _fill_color(self) -> QColor:
        if self._pulse_level > 0.0:
            return QColor(*styles.COLOR_BOX_PULSE)
        return QColor(*styles.COLOR_BOX)

    def _detail_color(self) -> QColor:
        return QColor(
            *(styles.COLOR_HOME if self.is_home else styles.COLOR_LABEL_JUMPS)
        )

    def _pulse_ring_rect(self, level: float | None = None) -> QRectF:
        """Retângulo do anel para o nível de pulso (maior quando o nível cai)."""
        if level is None:
            level = self._pulse_level
        spread = styles.BOX_PULSE_START + styles.BOX_PULSE_SPREAD * (1.0 - level)
        return self._box.adjusted(-spread, -spread, spread, spread)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not styles.show_nodes(self._zoom):
            return

        painter.setRenderHint(QPainter.Antialiasing, True)
        radius = styles.BOX_CORNER_RADIUS
        painter.setPen(QPen(self._border_color(), self._border_width()))
        painter.setBrush(self._fill_color())
        painter.drawRoundedRect(self._box, radius, radius)

        self._paint_pulse(painter)
        self._paint_texts(painter)

    def _paint_pulse(self, painter: QPainter) -> None:
        """Anel que expande e some em volta da caixa (sem deixar rastro)."""
        if self._pulse_level <= 0.0:
            return
        ring = self._pulse_ring_rect()
        alpha = int(220 * self._pulse_level)
        pen = QPen(QColor(*styles.with_alpha(styles.COLOR_PULSE_RING, alpha)))
        pen.setWidthF(1.8)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        radius = styles.BOX_CORNER_RADIUS + (
            ring.width() - self._box.width()
        ) / 2.0
        painter.drawRoundedRect(ring, radius, radius)

    def _paint_texts(self, painter: QPainter) -> None:
        _draw_outlined_text(
            painter,
            self.system_name,
            styles.BOX_NAME_Y,
            self._name_font,
            QColor(255, 255, 255),
            styles.BOX_TEXT_WIDTH,
        )
        detail_color = self._detail_color()
        _draw_outlined_text(
            painter,
            self._detail,
            styles.BOX_JUMPS_Y,
            self._jumps_font,
            detail_color,
            styles.BOX_TEXT_WIDTH,
        )

    def _detail_text(self) -> str:
        if self.distance is None:
            jumps = "?"
        elif self.is_home:
            jumps = "home"
        else:
            jumps = f"{self.distance}j"
        security = "?" if self.security is None else f"{self.security:.1f}"
        return f"{jumps} · {security}"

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

    def set_hovered(self, hovered: bool) -> None:
        """Destaque de hover controlado pela View (caixa ou sistema próximo)."""
        hovered = bool(hovered)
        if hovered == self._hover:
            return
        self._hover = hovered
        self.update()

    def hoverEnterEvent(self, event) -> None:
        self.set_hovered(True)
        self.hovered.emit(self.system_id)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self.set_hovered(False)
        super().hoverLeaveEvent(event)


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
    """Texto centralizado com contorno escuro (legível sobre a caixa)."""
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
    """Stargate: linha reta fina entre os centros das caixas.

    Fica abaixo das caixas: o trecho que cruzaria a caixa (e o texto) fica
    escondido pelo preenchimento, então o nome continua legível. A linha é
    cosmética (largura em px de tela). A mesma classe desenha os trechos da
    rota destacada, com cor, largura e plano z próprios.
    """

    def __init__(
        self,
        from_id: int,
        to_id: int,
        from_pos: QPointF,
        to_pos: QPointF,
        parent: QGraphicsItem | None = None,
        *,
        color: tuple[int, int, int] | None = None,
        width: float | None = None,
        z_value: float | None = None,
    ) -> None:
        super().__init__(QLineF(from_pos, to_pos), parent)
        self.from_id = from_id
        self.to_id = to_id
        self._zoom = 1.0
        pen = QPen(QColor(*(color or styles.COLOR_EDGE)))
        pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setWidthF(styles.GATE_LINE_WIDTH if width is None else width)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setZValue(styles.Z_EDGE if z_value is None else z_value)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setAcceptHoverEvents(False)
        self.setFlag(QGraphicsItem.ItemIsSelectable, False)

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom   # a linha é cosmética: a largura não muda com o zoom


__all__ = [
    "GateEdgeItem",
    "SystemNodeItem",
]
