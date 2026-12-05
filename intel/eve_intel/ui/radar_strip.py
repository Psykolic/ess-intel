"""Faixa de radar — overlay compacto que só aparece em alerta.

Janela própria (sem pai: ao minimizar a janela principal para jogar, a faixa
continua viva), sem moldura, sempre no topo e que **nunca rouba o foco**
(`WindowDoesNotAcceptFocus` + `WA_ShowWithoutActivating`). Por padrão os
cliques atravessam para o jogo (`WindowTransparentForInput`); sem isso, um
clique na faixa a dispensa. Funciona com o EVE em janela ou janela sem bordas
(tela cheia exclusiva fica por cima de qualquer overlay).

Visual: painel escuro translúcido com cantos chanfrados, filetes e colchetes
ciano, trilha segmentada de jumps (home à esquerda), blips com brilho e anel
de pulso, varredura animada e o último alerta à direita. Só fontes do sistema.

Custo zero fora do alerta: escondida, nenhum timer roda. Com movimento
reduzido não há animação — só o brilho estático e a idade a cada segundo.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from ..intel.models import CLEAR, DIRECTION, QUESTION, SIGHTING
from .radar_model import (
    RadarBlip,
    RadarFrame,
    format_age,
    jumps_label,
    lane_offsets,
    track_fraction,
)

STRIP_WIDTH = 860
STRIP_HEIGHT = 104
SCREEN_MARGIN = 10
CHAMFER = 16
ANIMATION_MS = 66          # ~15 fps só enquanto visível (30 fps custava ~20% de CPU)
SWEEP_PERIOD = 2.6         # segundos por varredura
PULSE_PERIOD = 1.5

# paleta
CYAN = QColor(79, 209, 255)
CYAN_DIM = QColor(79, 209, 255, 90)
INK = QColor(226, 242, 255)
INK_DIM = QColor(140, 170, 195)
PANEL_TOP = QColor(6, 14, 24, 228)
PANEL_BOTTOM = QColor(3, 8, 14, 236)
CLASS_COLORS = {
    SIGHTING: QColor(255, 64, 64),
    DIRECTION: QColor(255, 170, 40),
    QUESTION: QColor(140, 180, 255),
    CLEAR: QColor(90, 220, 140),
}

Clock = Callable[[], datetime]


class RadarStrip(QWidget):
    def __init__(
        self,
        *,
        home_name: str,
        min_jumps: int,
        max_jumps: int,
        hide_seconds: int = 12,
        opacity: int = 90,
        click_through: bool = True,
        position: str = "top",
        screen_name: str = "",
        reduced_motion: bool = False,
        clock: Clock | None = None,
    ) -> None:
        super().__init__(None)
        self.setObjectName("radarStrip")
        self.setWindowTitle("EVE Intel — radar")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(STRIP_WIDTH, STRIP_HEIGHT)

        self._clock: Clock = clock or (lambda: datetime.now(timezone.utc))
        self.frame = RadarFrame(home_name=home_name, min_jumps=min_jumps, max_jumps=max_jumps)
        self.hide_seconds = hide_seconds
        self.opacity = opacity
        self.click_through = click_through
        self.position = position
        self.screen_name = screen_name
        self.reduced_motion = reduced_motion
        self.phase: float | None = None   # fixa a animação (testes e capturas)
        self._shown_at = time.monotonic()

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.dismiss)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(ANIMATION_MS)
        self._anim_timer.timeout.connect(self.update)
        self._age_timer = QTimer(self)
        self._age_timer.setInterval(1000)
        self._age_timer.timeout.connect(self.update)

        self._apply_flags()

    # ------------------------------------------------------------------ #
    # Configuração                                                        #
    # ------------------------------------------------------------------ #

    def configure(
        self,
        *,
        home_name: str | None = None,
        min_jumps: int | None = None,
        max_jumps: int | None = None,
        hide_seconds: int | None = None,
        opacity: int | None = None,
        click_through: bool | None = None,
        position: str | None = None,
        screen_name: str | None = None,
        reduced_motion: bool | None = None,
    ) -> None:
        if home_name is not None and home_name != self.frame.home_name:
            self.frame.home_name = home_name
            self.frame.clear()   # distâncias antigas eram de outro home
        if min_jumps is not None:
            self.frame.min_jumps = min_jumps
        if max_jumps is not None:
            self.frame.max_jumps = max_jumps
        if hide_seconds is not None:
            self.hide_seconds = hide_seconds
        if opacity is not None:
            self.opacity = opacity
            self.setWindowOpacity(opacity / 100)
        if position is not None:
            self.position = position
        if screen_name is not None:
            self.screen_name = screen_name
        if reduced_motion is not None:
            self.reduced_motion = reduced_motion
        if click_through is not None and click_through != self.click_through:
            self.click_through = click_through
            self._apply_flags()   # flag de janela só vale depois de um novo show()
        if self.isVisible():
            self.place()
            self._sync_timers()
            self.update()

    def _apply_flags(self) -> None:
        was_visible = self.isVisible()
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if self.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        if was_visible:
            self.show()

    # ------------------------------------------------------------------ #
    # Mostrar / esconder                                                  #
    # ------------------------------------------------------------------ #

    def show_blips(self, blips: Sequence[RadarBlip]) -> None:
        """Alertas novos: acende (sem foco) e reinicia o tempo na tela."""
        if not blips:
            return
        self.frame.add(blips)
        if not self.isVisible():
            self._shown_at = time.monotonic()
            screen = self.target_screen()
            if screen is not None and self.screen() is not screen:
                self.setScreen(screen)
            self.place()
            self.setWindowOpacity(self.opacity / 100)
            self.show()
        self._hide_timer.start(self.hide_seconds * 1000)
        self._sync_timers()
        self.update()

    def dismiss(self) -> None:
        self._hide_timer.stop()
        self._anim_timer.stop()
        self._age_timer.stop()
        self.hide()
        self.frame.clear()

    def target_screen(self):
        """A tela escolhida, se conectada; senão a principal."""
        if self.screen_name:
            for screen in QGuiApplication.screens():
                if screen.name() == self.screen_name:
                    return screen
        return QGuiApplication.primaryScreen()

    def place(self) -> None:
        """Topo/base × centro/esquerda/direita da tela escolhida (ou principal).

        `top`/`bottom` continuam centralizando. Tela mais estreita que a faixa:
        encosta em `area.x()` (como o centro já faz).
        """
        screen = self.target_screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if self.position.endswith("-left"):
            x = area.x() + SCREEN_MARGIN
        elif self.position.endswith("-right"):
            x = area.x() + max(
                area.width() - self.width() - SCREEN_MARGIN, 0
            )
        else:
            x = area.x() + max((area.width() - self.width()) // 2, 0)
        if self.position.startswith("bottom"):
            y = area.y() + area.height() - self.height() - SCREEN_MARGIN
        else:
            y = area.y() + SCREEN_MARGIN
        self.move(x, y)

    def _sync_timers(self) -> None:
        if not self.isVisible():
            self._anim_timer.stop()
            self._age_timer.stop()
            return
        if self.reduced_motion:
            self._anim_timer.stop()
            self._age_timer.start()
        else:
            self._age_timer.stop()
            self._anim_timer.start()

    @property
    def animating(self) -> bool:
        return self._anim_timer.isActive()

    def mousePressEvent(self, event) -> None:   # só sem click-through
        self.dismiss()
        event.accept()

    # ------------------------------------------------------------------ #
    # Pintura                                                             #
    # ------------------------------------------------------------------ #

    def _t(self) -> float:
        if self.phase is not None:
            return self.phase
        return time.monotonic() - self._shown_at

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        try:
            self.paint(painter)
        finally:
            painter.end()

    def paint(self, painter: QPainter) -> None:
        t = self._t()
        animated = not self.reduced_motion
        # entrada: 180 ms de fade (sem animação, aparece direto)
        if animated and t < 0.18:
            painter.setOpacity(max(t / 0.18, 0.05))

        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        left = QRectF(rect.left() + 18, rect.top() + 10, 150, rect.height() - 20)
        right = QRectF(rect.right() - 258, rect.top() + 10, 244, rect.height() - 20)
        track = QRectF(left.right() + 26, rect.top() + 14,
                       right.left() - left.right() - 50, rect.height() - 28)

        # Fundo fixo (painel, divisores, trilha, textos do home) vem de um
        # pixmap: redesenhá-lo a 30 fps era a maior parte do custo de CPU.
        painter.drawPixmap(0, 0, self._static_layer(rect, left, right, track))
        self._paint_home_live(painter, left, t, animated)
        self._paint_track_live(painter, track, t, animated)
        self._paint_latest(painter, right)

    def _static_layer(self, rect: QRectF, left: QRectF, right: QRectF,
                      track: QRectF) -> QPixmap:
        dpr = self.devicePixelRatioF()
        frame = self.frame
        key = (self.width(), self.height(), dpr, frame.home_name,
               frame.min_jumps, frame.max_jumps)
        cached = getattr(self, "_static_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        pixmap = QPixmap(max(1, round(self.width() * dpr)),
                         max(1, round(self.height() * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        try:
            self._paint_panel(p, rect)
            self._paint_home_static(p, left)
            self._paint_divider(p, left.right() + 10, rect)
            self._paint_track_static(p, track)
            self._paint_divider(p, right.left() - 12, rect)
        finally:
            p.end()
        self._static_cache = (key, pixmap)
        return pixmap

    # --- painel ---------------------------------------------------------- #

    def _panel_path(self, rect: QRectF) -> QPainterPath:
        c = CHAMFER
        poly = QPolygonF([
            QPointF(rect.left() + c, rect.top()),
            QPointF(rect.right(), rect.top()),
            QPointF(rect.right(), rect.bottom() - c),
            QPointF(rect.right() - c, rect.bottom()),
            QPointF(rect.left(), rect.bottom()),
            QPointF(rect.left(), rect.top() + c),
        ])
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        return path

    def _paint_panel(self, painter: QPainter, rect: QRectF) -> None:
        path = self._panel_path(rect)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, PANEL_TOP)
        gradient.setColorAt(1.0, PANEL_BOTTOM)
        painter.fillPath(path, QBrush(gradient))

        # linhas de varredura bem sutis (textura de monitor)
        painter.save()
        painter.setClipPath(path)
        painter.setPen(QPen(QColor(79, 209, 255, 10), 1))
        y = rect.top() + 2
        while y < rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += 3
        # brilho ciano no topo
        glow = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + 22))
        glow.setColorAt(0.0, QColor(79, 209, 255, 38))
        glow.setColorAt(1.0, QColor(79, 209, 255, 0))
        painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 22), QBrush(glow))
        painter.restore()

        painter.setPen(QPen(QColor(79, 209, 255, 70), 1))
        painter.drawPath(path)

        # colchetes de canto, mais fortes
        painter.setPen(QPen(CYAN, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
        c, arm = CHAMFER, 26
        painter.drawPolyline(QPolygonF([
            QPointF(rect.left(), rect.top() + c + arm),
            QPointF(rect.left(), rect.top() + c),
            QPointF(rect.left() + c, rect.top()),
            QPointF(rect.left() + c + arm, rect.top()),
        ]))
        painter.drawPolyline(QPolygonF([
            QPointF(rect.right(), rect.bottom() - c - arm),
            QPointF(rect.right(), rect.bottom() - c),
            QPointF(rect.right() - c, rect.bottom()),
            QPointF(rect.right() - c - arm, rect.bottom()),
        ]))
        painter.drawLine(QPointF(rect.right() - arm, rect.top()),
                         QPointF(rect.right(), rect.top()))
        painter.drawLine(QPointF(rect.right(), rect.top()),
                         QPointF(rect.right(), rect.top() + 10))
        painter.drawLine(QPointF(rect.left(), rect.bottom() - 10),
                         QPointF(rect.left(), rect.bottom()))
        painter.drawLine(QPointF(rect.left(), rect.bottom()),
                         QPointF(rect.left() + arm, rect.bottom()))

    def _paint_divider(self, painter: QPainter, x: float, rect: QRectF) -> None:
        top, bottom = rect.top() + 14, rect.bottom() - 14
        painter.setPen(QPen(QColor(79, 209, 255, 55), 1))
        painter.drawLine(QPointF(x, top), QPointF(x, bottom))
        painter.setPen(QPen(CYAN, 1))
        for y in (top, bottom):
            painter.drawLine(QPointF(x - 3, y), QPointF(x + 3, y))

    # --- bloco do home --------------------------------------------------- #

    def _paint_home(self, painter: QPainter, area: QRectF, t: float, animated: bool) -> None:
        self._paint_home_static(painter, area)
        self._paint_home_live(painter, area, t, animated)

    def _paint_home_live(self, painter: QPainter, area: QRectF, t: float,
                         animated: bool) -> None:
        latest = self.frame.latest
        alert_color = _class_color(latest) if latest else CYAN

        # indicador "ao vivo": losango que pisca
        blink = 1.0 if not animated else 0.45 + 0.55 * (0.5 + 0.5 * math.cos(t * 2 * math.pi / 1.2))
        dot = QColor(alert_color)
        dot.setAlphaF(blink)
        _diamond(painter, QPointF(area.left() + 4, area.top() + 8), 4, dot)
        painter.setFont(_font(7.5, bold=True, spacing=190))
        painter.setPen(alert_color)
        painter.drawText(QPointF(area.left() + 14, area.top() + 12), "ALERTA")

    def _paint_home_static(self, painter: QPainter, area: QRectF) -> None:
        painter.setFont(_font(17, bold=True, spacing=104))
        painter.setPen(INK)
        name = _elide(painter, self.frame.home_name.upper(), area.width())
        painter.drawText(QPointF(area.left(), area.top() + 44), name)

        painter.setFont(_font(7.5, spacing=160))
        painter.setPen(INK_DIM)
        painter.drawText(
            QPointF(area.left(), area.bottom() - 4),
            f"HOME  ·  FAIXA {self.frame.min_jumps}–{self.frame.max_jumps}J",
        )

    # --- trilha ---------------------------------------------------------- #

    def _paint_track(self, painter: QPainter, area: QRectF, t: float, animated: bool) -> None:
        self._paint_track_static(painter, area)
        self._paint_track_live(painter, area, t, animated)

    def _paint_track_static(self, painter: QPainter, area: QRectF) -> None:
        frame = self.frame
        max_j = max(frame.max_jumps, 1)
        base_y = area.bottom() - 18
        x0, x1 = area.left(), area.right()

        def x_of(distance: int) -> float:
            return x0 + (x1 - x0) * track_fraction(distance, max_j)

        # faixa sonora (min..max) iluminada sob a trilha
        band = QRectF(x_of(frame.min_jumps), base_y - 3, x_of(max_j) - x_of(frame.min_jumps), 6)
        band_grad = QLinearGradient(band.topLeft(), band.topRight())
        band_grad.setColorAt(0.0, QColor(79, 209, 255, 70))
        band_grad.setColorAt(1.0, QColor(79, 209, 255, 15))
        painter.fillRect(band, QBrush(band_grad))

        # trilha segmentada: um segmento por jump, com pequeno respiro
        painter.setPen(QPen(QColor(79, 209, 255, 150), 1.4))
        gap = 3.0 if max_j <= 20 else 0.0
        for j in range(max_j):
            a, b = x_of(j) + gap, x_of(j + 1) - gap
            painter.drawLine(QPointF(a, base_y), QPointF(b, base_y))

        # marcas e números dos jumps
        step = _label_step(max_j)
        painter.setFont(_font(7, bold=True, spacing=110))
        metrics = QFontMetrics(painter.font())
        for j in range(max_j + 1):
            x = x_of(j)
            major = j % step == 0 or j == max_j
            painter.setPen(QPen(CYAN if major else CYAN_DIM, 1))
            height = 7 if major else 3
            painter.drawLine(QPointF(x, base_y - height), QPointF(x, base_y + height))
            if major:
                label = "H" if j == 0 else str(j)
                painter.setPen(INK_DIM)
                painter.drawText(
                    QPointF(x - metrics.horizontalAdvance(label) / 2, base_y + 17), label
                )

    def _paint_track_live(self, painter: QPainter, area: QRectF, t: float,
                          animated: bool) -> None:
        frame = self.frame
        max_j = max(frame.max_jumps, 1)
        base_y = area.bottom() - 18
        x0, x1 = area.left(), area.right()

        def x_of(distance: int) -> float:
            return x0 + (x1 - x0) * track_fraction(distance, max_j)

        # varredura: feixe vertical com rastro
        if animated:
            sweep = (t % SWEEP_PERIOD) / SWEEP_PERIOD
            sx = x0 + (x1 - x0) * sweep
            tail = QLinearGradient(QPointF(sx - 90, 0), QPointF(sx, 0))
            tail.setColorAt(0.0, QColor(79, 209, 255, 0))
            tail.setColorAt(1.0, QColor(79, 209, 255, 46))
            painter.fillRect(QRectF(max(sx - 90, x0), area.top(), min(90, sx - x0),
                                    base_y - area.top() + 6), QBrush(tail))
            painter.setPen(QPen(QColor(150, 230, 255, 170), 1))
            painter.drawLine(QPointF(sx, area.top()), QPointF(sx, base_y + 6))

        # blips (mais antigo primeiro → o mais novo fica por cima)
        lanes = lane_offsets(frame.blips)
        newest = frame.latest.alert_id if frame.latest else None
        centers = {
            blip.alert_id: QPointF(x_of(blip.distance),
                                   base_y - 16 - lanes.get(blip.alert_id, 0) * 15)
            for blip in frame.blips
        }
        painter.setFont(_font(8, bold=True, spacing=104))
        metrics = QFontMetrics(painter.font())
        for blip in reversed(frame.blips):
            center = centers[blip.alert_id]
            is_newest = blip.alert_id == newest
            reach = center.x() + 11 + metrics.horizontalAdvance(blip.headline) + 6
            crowded = any(
                other != blip.alert_id
                and abs(point.y() - center.y()) < 12
                and center.x() < point.x() - 8 < reach
                for other, point in centers.items()
            )
            self._paint_blip(painter, blip, center, t, animated,
                             newest=is_newest, lane=lanes.get(blip.alert_id, 0),
                             show_label=is_newest or not crowded)

    def _paint_blip(
        self, painter: QPainter, blip: RadarBlip, center: QPointF, t: float,
        animated: bool, *, newest: bool, lane: int, show_label: bool = True,
    ) -> None:
        color = _class_color(blip)
        age = blip.age_seconds(self._clock())
        fade = 1.0 if age < 60 else max(0.45, 1.0 - (age - 60) / 600)

        # haste até a trilha
        stem = QColor(color)
        stem.setAlphaF(0.35 * fade)
        painter.setPen(QPen(stem, 1, Qt.PenStyle.DotLine))
        painter.drawLine(center, QPointF(center.x(), center.y() + 16 + lane * 15))

        # brilho
        glow = QRadialGradient(center, 16)
        inner = QColor(color)
        inner.setAlphaF(0.55 * fade)
        outer = QColor(color)
        outer.setAlpha(0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(center, 16, 16)

        # anel de pulso (só o mais novo, só com animação)
        if animated and newest:
            p = (t % PULSE_PERIOD) / PULSE_PERIOD
            ring = QColor(color)
            ring.setAlphaF((1.0 - p) * 0.8)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ring, 1.5))
            radius = 6 + p * 18
            painter.drawEllipse(center, radius, radius)
        elif newest:   # movimento reduzido: anel fixo
            ring = QColor(color)
            ring.setAlphaF(0.6)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ring, 1.2))
            painter.drawEllipse(center, 11, 11)

        core = QColor(color)
        core.setAlphaF(fade)
        _diamond(painter, center, 6 if newest else 4.5, core, outline=QColor(255, 255, 255, 200))

        if not show_label:   # colidiria com o blip vizinho; o detalhe está à direita
            return
        # rótulo ao lado do blip
        painter.setFont(_font(8, bold=True, spacing=104))
        text = blip.headline
        metrics = QFontMetrics(painter.font())
        width = metrics.horizontalAdvance(text)
        lx = center.x() + 11
        if lx + width > self.width() - 280:   # perto da borda: rótulo à esquerda
            lx = center.x() - 11 - width
        label = QColor(INK if newest else INK_DIM)
        label.setAlphaF(fade)
        painter.setPen(label)
        painter.drawText(QPointF(lx, center.y() + 4), text)

    # --- último alerta --------------------------------------------------- #

    def _paint_latest(self, painter: QPainter, area: QRectF) -> None:
        blip = self.frame.latest
        if blip is None:
            painter.setFont(_font(8, spacing=150))
            painter.setPen(INK_DIM)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "SEM ALERTAS")
            return
        color = _class_color(blip)

        # etiqueta da classe
        painter.setFont(_font(7, bold=True, spacing=160))
        metrics = QFontMetrics(painter.font())
        tag = blip.tag
        chip = QRectF(area.left(), area.top() + 1, metrics.horizontalAdvance(tag) + 14, 14)
        fill = QColor(color)
        fill.setAlpha(60)
        painter.setPen(QPen(color, 1))
        painter.setBrush(fill)
        painter.drawPolygon(_chip(chip))
        painter.setPen(INK)
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, tag)

        # idade e contagem à direita
        age = format_age(blip.age_seconds(self._clock()))
        extra = f"+{len(self.frame.blips) - 1}  ·  " if len(self.frame.blips) > 1 else ""
        painter.setFont(_font(7.5, bold=True, spacing=140))
        painter.setPen(INK_DIM)
        painter.drawText(
            QRectF(chip.right() + 6, area.top(), area.right() - chip.right() - 6, 16),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{extra}{age}",
        )

        # sistema e distância
        painter.setFont(_font(15, bold=True, spacing=103))
        metrics = QFontMetrics(painter.font())
        jumps = jumps_label(blip.distance)
        painter.setFont(_font(9, bold=True, spacing=120))
        jumps_width = QFontMetrics(painter.font()).horizontalAdvance(jumps)
        painter.setFont(_font(15, bold=True, spacing=103))
        name = _elide(painter, blip.headline.upper(), area.width() - jumps_width - 12)
        painter.setPen(color.lighter(125))
        painter.drawText(QPointF(area.left(), area.top() + 40), name)
        painter.setFont(_font(9, bold=True, spacing=120))
        painter.setPen(INK)
        painter.drawText(
            QPointF(area.left() + metrics.horizontalAdvance(name) + 10, area.top() + 40), jumps
        )

        # relato: autor › texto
        painter.setFont(_font(8))
        painter.setPen(INK_DIM)
        line = f"{blip.author} › {blip.text}" if blip.author else blip.text
        painter.drawText(
            QPointF(area.left(), area.bottom() - 4),
            _elide(painter, line, area.width()),
        )


# ---------------------------------------------------------------------- #
# Auxiliares de desenho                                                    #
# ---------------------------------------------------------------------- #


def _class_color(blip: RadarBlip) -> QColor:
    return QColor(CLASS_COLORS.get(blip.mention_class, CLASS_COLORS[SIGHTING]))


def _font(points: float, *, bold: bool = False, spacing: float = 100) -> QFont:
    font = QFont()
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setPointSizeF(points)
    font.setBold(bold)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, spacing)
    return font


def _elide(painter: QPainter, text: str, width: float) -> str:
    return QFontMetrics(painter.font()).elidedText(
        text, Qt.TextElideMode.ElideRight, int(width)
    )


def _diamond(
    painter: QPainter, center: QPointF, size: float, color: QColor,
    outline: QColor | None = None,
) -> None:
    poly = QPolygonF([
        QPointF(center.x(), center.y() - size),
        QPointF(center.x() + size, center.y()),
        QPointF(center.x(), center.y() + size),
        QPointF(center.x() - size, center.y()),
    ])
    painter.setBrush(color)
    painter.setPen(QPen(outline, 1) if outline is not None else Qt.PenStyle.NoPen)
    painter.drawPolygon(poly)


def _chip(rect: QRectF) -> QPolygonF:
    c = 4
    return QPolygonF([
        QPointF(rect.left() + c, rect.top()),
        QPointF(rect.right(), rect.top()),
        QPointF(rect.right(), rect.bottom() - c),
        QPointF(rect.right() - c, rect.bottom()),
        QPointF(rect.left(), rect.bottom()),
        QPointF(rect.left(), rect.top() + c),
    ])


def _label_step(max_jumps: int) -> int:
    for step in (1, 2, 5, 10, 20, 50):
        if max_jumps / step <= 12:
            return step
    return 100


def sample_blips(now: datetime | None = None) -> list[RadarBlip]:
    """Alertas de exemplo para o botão “Testar faixa” (nada vai ao banco)."""
    when = now or datetime.now(timezone.utc)
    return [
        RadarBlip(
            alert_id=-1, system_id=0, system_name="TESTE", distance=2,
            mention_class=SIGHTING, quantity=3, author="EVE Intel",
            text="teste da faixa de radar — posição e opacidade", channel="",
            emitted_at=when,
        )
    ]


__all__ = ["CLASS_COLORS", "RadarStrip", "sample_blips"]
