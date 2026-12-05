"""Janela pequena do cronômetro (ESS-Intel 9.0, F2).

Sempre no topo, sem moldura do sistema, três modos (design aprovado):

- ``full``    — 280 px: título, selo de confiança, tempo grande, barra, status,
  linha de intel (só quando há alerta) e botões;
- ``compact`` — 216 px: tempo, selo curto, barra, intel e botões;
- ``ultra``   — 220×52: tempo, ponto de confiança e os botões iniciar/pausar e
  reload (quando há personagem); intel ativo pinta a borda esquerda de vermelho;
  o tooltip traz o status completo.

Toda regra de ciclo/payout/Wallet vem do motor do ESS (``TimerEngineMixin`` +
``TimerSyncMixin`` + ``TimerCycleMixin``); esta classe só desenha e agenda.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from evetimer.config.storage import _load_config, update_config
from evetimer.core.timer import TimerCycleMixin, format_remaining
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.services.timer_engine import (
    VISUAL_MODES,
    TimerEngineMixin,
    initial_status_role,
    timer_role,
    wallet_phase_suffix,
)

from . import palette as P
from .qt_host import QtScheduleMixin

WIDTH = {"full": 280, "compact": 216, "ultra": 220}
ULTRA_HEIGHT = 52
RELOAD_TIP = ("Reload: clique assim que o aviso de payout aparecer no jogo para ajustar o "
              "cronômetro. O primeiro ciclo pode ter 2 a 3 min de diferença; o ESI não serve "
              "para isso, pois atrasa.")


class ElidedLabel(QLabel):
    """Rótulo de uma linha que corta com reticências em vez de vazar."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def setText(self, text: str) -> None:  # noqa: N802 (API Qt)
        self._full = text or ""
        self.setToolTip(self._full if self._elided(self.width()) != self._full else "")
        super().setText(self._full)

    def full_text(self) -> str:
        return self._full

    def _elided(self, width: int) -> str:
        return self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, width))

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        painter.drawText(rect, int(self.alignment()) | Qt.AlignmentFlag.AlignVCenter,
                         self._elided(rect.width()))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.setToolTip(self._full if self._elided(self.width()) != self._full else "")


class ProgressLine(QWidget):
    """Barra fina do tempo restante (trilho + preenchimento)."""

    def __init__(self, height: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(height)
        self.fraction = 1.0
        self.color = QColor(P.CYCLE)

    def set_value(self, fraction: float, color: str) -> None:
        fraction = max(0.0, min(1.0, fraction))
        if abs(fraction - self.fraction) < 1e-4 and QColor(color) == self.color:
            return
        self.fraction, self.color = fraction, QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        r = self.height() / 2
        painter.setBrush(QColor(P.TRACK))
        painter.drawRoundedRect(QRectF(self.rect()), r, r)
        if self.fraction > 0:
            painter.setBrush(self.color)
            painter.drawRoundedRect(QRectF(0, 0, self.width() * self.fraction, self.height()), r, r)


class Panel(QFrame):
    """Painel arredondado (a janela é transparente em volta)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.intel_edge = False

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(P.BORDER), 1))
        painter.setBrush(QColor(P.PANEL))
        painter.drawRoundedRect(rect, 10, 10)
        if self.intel_edge:
            clip = QPainterPath()
            clip.addRoundedRect(rect, 10, 10)
            painter.setClipPath(clip)
            painter.fillRect(QRectF(0, 0, 3, self.height()), QColor(P.HOSTILE))


def _button_style(fill: str, border: str | None = None) -> str:
    edge = f"1px solid {border}" if border else "0"
    return (f"QPushButton{{background:{fill};border:{edge};border-radius:6px;color:{P.TEXT};"
            f"font-weight:600;padding:0 10px}}"
            f"QPushButton:hover{{border:1px solid {P.SYNC}}}"
            f"QPushButton:focus{{border:1px solid {P.SYNC}}}")


class TimerWindow(QtScheduleMixin, TimerEngineMixin, TimerSyncMixin, TimerCycleMixin, QWidget):
    """Cronômetro do ciclo ESS em Qt (host do motor do ESS)."""

    dashboard_requested = Signal()
    closed = Signal()
    theme_changed = Signal(str)

    def __init__(self, sync: dict | None, cfg: dict | None = None, *, start: bool = True,
                 intel_source=None, intel_beep: bool | None = None,
                 parent: QWidget | None = None) -> None:
        QWidget.__init__(self, parent)
        self._init_schedule()
        cfg = _load_config() if cfg is None else cfg
        # F4b: o app conjunto injeta a leitura em memoria; quando a fonte diz
        # que o intel roda dentro do app, o som é do intel (beep mudo sem
        # tocar no valor salvo na config).
        if intel_beep is None and getattr(intel_source, "owns_sound", False):
            intel_beep = False
        self._init_engine_state(sync, cfg, intel_source=intel_source, intel_beep=intel_beep)
        P.apply_theme(P.theme_from_config(cfg))
        self._drag_from: QPoint | None = None
        self.panel: Panel | None = None
        self.time_label: QLabel | None = None
        self.progress: ProgressLine | None = None
        self.status_label: ElidedLabel | None = None
        self.confidence_label: QLabel | None = None
        self.intel_label: ElidedLabel | None = None
        self.start_btn: QPushButton | None = None
        self.reload_btn: QPushButton | None = None
        self.dashboard_btn: QPushButton | None = None
        self._confidence_text = ""
        self._confidence_role = "fg_hint"
        self._intel_visible = False

        self.setWindowTitle("ESS-Intel · cronômetro")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self._show_menu(self.mapToGlobal(pos)))
        for key, slot in (("F4", self._open_dashboard), ("F8", self.start),
                          ("F9", self.toggle), ("Esc", self.close)):
            QShortcut(QKeySequence(key), self, activated=slot)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self._root_layout = root
        self._build_ui()
        if start:
            self._start_engine()

    # --- construção -------------------------------------------------------
    def _build_ui(self) -> None:
        if self.panel is not None:
            self._root_layout.removeWidget(self.panel)
            self.panel.deleteLater()
        self.time_label = self.progress = self.status_label = None
        self.confidence_label = self.intel_label = None
        self.start_btn = self.reload_btn = self.dashboard_btn = None
        self.panel = Panel(self)
        self._root_layout.addWidget(self.panel)
        builder = {"full": self._build_full, "compact": self._build_compact,
                   "ultra": self._build_ultra}[self.visual_mode]
        builder()
        self._intel_visible = False
        self._paint_intel()
        self._apply_intel_layout(force=True)
        self._render()
        self._set_running_style(self.running)
        if self._confidence_text:
            self._show_confidence(self._confidence_text, self._confidence_role)
        if self._status_text:
            self._repaint_status()
        elif self.status_label is not None:
            self._paint_status_role(self._initial_status_text(), initial_status_role(self))

    def _label(self, text: str, families, px: int, weight: int, color: str) -> QLabel:
        label = QLabel(text)
        label.setFont(P.font(families, px, weight))
        label.setStyleSheet(f"color:{color};background:transparent")
        return label

    def _elided(self, families, px: int, color: str) -> ElidedLabel:
        label = ElidedLabel()
        label.setFont(P.font(families, px))
        label.setStyleSheet(f"color:{color};background:transparent")
        return label

    def _badge(self, px: int) -> QLabel:
        badge = QLabel()
        badge.setFont(P.font(P.TEXT_FONT, px, 700))
        badge.setVisible(False)
        return badge

    def _intel_box(self, px: int, boxed: bool) -> ElidedLabel:
        label = self._elided(P.TEXT_FONT, px, P.INTEL_TEXT)
        if boxed:
            label.setStyleSheet(f"color:{P.INTEL_TEXT};background:{P.INTEL_BG};"
                                f"border:1px solid {P.INTEL_BORDER};border-radius:6px;"
                                "padding:4px 8px")
        label.setVisible(False)
        return label

    def _buttons(self, height: int, with_dashboard: bool,
                 compact: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self.start_btn = QPushButton()
        self.start_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # teclado: F8/F9
        self.start_btn.setFixedHeight(height)
        if compact:
            self.start_btn.setFixedWidth(24)
        self.start_btn.clicked.connect(self.toggle)
        row.addWidget(self.start_btn, 0 if compact else (1 if not with_dashboard else 0))
        if self.sync_info:
            self.reload_btn = QPushButton("⟳")
            self.reload_btn.setAccessibleName("Reload: payout recebido")
            self.reload_btn.setToolTip(RELOAD_TIP)
            self.reload_btn.setFixedHeight(height)
            if compact:
                self.reload_btn.setFixedWidth(24)
            self.reload_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.reload_btn.setStyleSheet(
                _button_style(P.BUTTON, P.BUTTON_BORDER)
                + f"QPushButton{{color:{P.SYNC_TEXT};font-size:{13 if compact else 16}px}}"
                + ("QPushButton{padding:0}" if compact else ""))
            self.reload_btn.clicked.connect(self._reload_timer)
            row.addWidget(self.reload_btn, 0 if compact else (1 if not with_dashboard else 0))
        if with_dashboard:
            self.dashboard_btn = QPushButton("Dashboard")
            self.dashboard_btn.setFixedHeight(height)
            self.dashboard_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.dashboard_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
            self.dashboard_btn.setStyleSheet(_button_style(P.BUTTON, P.BUTTON_BORDER))
            self.dashboard_btn.clicked.connect(self._open_dashboard)
            row.addWidget(self.dashboard_btn, 1)
        if with_dashboard:
            for btn in (self.start_btn, self.reload_btn):
                if btn is not None:
                    btn.setFixedWidth(44)
        return row

    def _build_full(self) -> None:
        box = QVBoxLayout(self.panel)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(4)
        head = QHBoxLayout()
        title = "ESS · CICLO" if not self.char_name else f"ESS · {self.char_name.upper()}"
        head_label = self._elided(P.TITLE_FONT, 12, P.CYCLE_TEXT)
        head_label.setFont(P.font(P.TITLE_FONT, 12, 700))
        head_label.setText(title)
        head.addWidget(head_label, 1)
        self.confidence_label = self._badge(11)
        head.addWidget(self.confidence_label)
        box.addLayout(head)
        self.time_label = self._label("20:00", P.MONO_FONT, 54, 700, P.TIME)
        self.time_label.setFixedHeight(56)   # só dígitos: dispensa a descendente
        box.addWidget(self.time_label)
        self.progress = ProgressLine(4)
        box.addWidget(self.progress)
        self.status_label = self._elided(P.TEXT_FONT, 12, P.MUTED)
        self.status_label.setFixedHeight(16)
        box.addWidget(self.status_label)
        self.intel_label = self._intel_box(12, boxed=True)
        self.intel_label.setFixedHeight(28)
        box.addWidget(self.intel_label)
        box.addLayout(self._buttons(36, with_dashboard=True))

    def _build_compact(self) -> None:
        box = QVBoxLayout(self.panel)
        box.setContentsMargins(10, 8, 10, 10)
        box.setSpacing(4)
        head = QHBoxLayout()
        self.time_label = self._label("20:00", P.MONO_FONT, 38, 700, P.TIME)
        self.time_label.setFixedHeight(40)
        head.addWidget(self.time_label, 1)
        self.confidence_label = self._badge(10)
        head.addWidget(self.confidence_label, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(head)
        self.progress = ProgressLine(3)
        box.addWidget(self.progress)
        self.intel_label = self._intel_box(11, boxed=False)
        self.intel_label.setFixedHeight(16)
        box.addWidget(self.intel_label)
        box.addLayout(self._buttons(32, with_dashboard=False))

    def _build_ultra(self) -> None:
        box = QHBoxLayout(self.panel)
        box.setContentsMargins(12, 0, 12, 0)
        box.setSpacing(6)
        self.time_label = self._label("20:00", P.MONO_FONT, 28, 700, P.TIME)
        box.addWidget(self.time_label, 1)
        self.confidence_label = QLabel()
        self.confidence_label.setFixedSize(8, 8)
        box.addWidget(self.confidence_label)
        box.addLayout(self._buttons(24, with_dashboard=False, compact=True))
        self.panel.setToolTip(self._status_details())

    def _initial_status_text(self) -> str:
        return self._initial_status_base() + wallet_phase_suffix(self)

    # --- desenho pedido pelo motor ---------------------------------------
    def _render(self) -> None:
        if self.time_label is None:
            return
        exact = None
        if self.running and self._deadline is not None:
            exact = self._deadline - time.monotonic()
        tenths = exact is not None and 0 < exact <= 10
        shown = exact if tenths else self.remaining
        role = timer_role(self.remaining)
        self.time_label.setText(format_remaining(shown, tenths=tenths))
        self.time_label.setStyleSheet(f"color:{P.role_color(role)};background:transparent")
        if self.progress is not None:
            bar = P.HOSTILE if role == "fg_alerta" else P.CYCLE
            self.progress.set_value(self.remaining / self._cycle_seconds, bar)

    def _flash(self, step: int = 0) -> None:
        if self.time_label is None:
            return
        if self._flash_job is not None:
            self.after_cancel(self._flash_job)
            self._flash_job = None
        colors = [P.role_color("fg_reset"), P.role_color(timer_role(self.remaining))]
        self.time_label.setStyleSheet(f"color:{colors[step % 2]};background:transparent")
        if step < 3:
            self._flash_job = self.after(120, lambda: self._flash(step + 1))
        else:
            self._flash_job = None
            self._render()

    def _status(self, text: str, role: str | None = None) -> None:
        # Guardado mesmo sem linha de status (compacto/ultra): o tooltip mostra.
        self._status_text = text
        self._status_color = role
        self._status_at = time.monotonic()
        self._diag_pill = False   # evento do ciclo tem prioridade sobre o Δ
        self._paint_status_role(text, role)

    def _paint_status_role(self, text: str | None, role: str | None) -> None:
        text = text or ""
        suffix = wallet_phase_suffix(self)
        if suffix and text and "fase deslocada" not in text:
            text = f"{text}{suffix}"
        if self.status_label is not None:
            self.status_label.setText(text)
            self.status_label.setStyleSheet(f"color:{P.role_color(role, P.MUTED)};"
                                            "background:transparent")
        if self.panel is not None and self.visual_mode != "full":
            self.panel.setToolTip(self._status_details())

    def _repaint_status(self) -> None:
        self._paint_status_role(self._status_text, self._status_color)

    def _has_status_area(self) -> bool:
        return self.status_label is not None

    def _show_confidence(self, text: str, role: str) -> None:
        self._confidence_text, self._confidence_role = text, role
        label = self.confidence_label
        if label is None:
            return
        fill, ink = P.badge_colors(role)
        if self.visual_mode == "ultra":
            label.setStyleSheet(f"background:{fill};border-radius:4px")
            label.setToolTip(text)
            return
        label.setText(text)
        label.setToolTip(text)
        label.setStyleSheet(f"color:{ink};background:{fill};border-radius:4px;padding:2px 6px")
        label.setVisible(bool(text))

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)

    def _set_running_style(self, running: bool) -> None:
        if self.start_btn is None:
            return
        self.start_btn.setText("❚❚" if running else "▶")
        self.start_btn.setAccessibleName("Pausar" if running else "Iniciar")
        self.start_btn.setToolTip("Pausar (F9)" if running else "Iniciar (F8)")
        compact = "padding:0" if self.visual_mode == "ultra" else ""
        self.start_btn.setStyleSheet(
            _button_style(P.CYCLE)
            + f"QPushButton{{color:{P.ON_CYCLE};font-size:13px;{compact}}}")

    def _paint_intel(self) -> None:
        level = getattr(self, "_intel_level", "nada")
        text = getattr(self, "_intel_text", "")
        if self.intel_label is not None:
            self.intel_label.setText(text)
            color = P.INTEL_TEXT if level == "alerta" else P.MUTED
            if self.visual_mode == "compact":
                self.intel_label.setStyleSheet(f"color:{color};background:transparent")
        if self.panel is not None and self.visual_mode == "ultra":
            self.panel.intel_edge = level == "alerta"
            self.panel.setToolTip(self._status_details()
                                  + (f"\nIntel: {text}" if level != "nada" and text else ""))
            self.panel.update()

    def _apply_intel_layout(self, force: bool = False) -> None:
        """Mostra a linha de intel só quando há algo; a janela cresce junto."""
        want = getattr(self, "_intel_level", "nada") != "nada" and self.intel_label is not None
        if not force and want == self._intel_visible:
            return
        self._intel_visible = want
        if self.intel_label is not None:
            self.intel_label.setVisible(want)
        self._fit_size()

    def _fit_size(self) -> None:
        width = WIDTH[self.visual_mode]
        if self.visual_mode == "ultra":
            self.setFixedSize(width, ULTRA_HEIGHT)
            return
        layout = self.panel.layout()
        layout.activate()
        height = layout.heightForWidth(width) if layout.hasHeightForWidth() else -1
        if height <= 0:
            height = layout.sizeHint().height()
        self.setFixedSize(width, height)

    # --- ações -----------------------------------------------------------
    def _open_dashboard(self) -> None:
        self.dashboard_requested.emit()

    def _set_visual(self, mode: str) -> None:
        if mode not in VISUAL_MODES or mode == self.visual_mode:
            return
        self.visual_mode = mode
        update_config(visual_mode=mode)
        self._build_ui()

    def _set_theme(self, name: str) -> None:
        if name not in P.THEMES or name == P.theme_name:
            return
        P.apply_theme(name)
        update_config(theme=name)
        self._build_ui()
        self.theme_changed.emit(name)

    def _show_menu(self, global_pos: QPoint) -> QMenu:
        menu = QMenu(self)
        group = QActionGroup(menu)
        for mode, label in (("full", "Visual: Normal"), ("compact", "Visual: Compacto"),
                            ("ultra", "Visual: Ultra")):
            action = QAction(label, menu, checkable=True, checked=mode == self.visual_mode)
            action.triggered.connect(lambda _c=False, m=mode: self._set_visual(m))
            group.addAction(action)
            menu.addAction(action)
        themes = menu.addMenu("Tema")
        theme_group = QActionGroup(themes)
        for name, label in (("claro", "Claro"), ("escuro", "Escuro")):
            action = QAction(label, themes, checkable=True, checked=name == P.theme_name)
            action.triggered.connect(lambda _c=False, n=name: self._set_theme(n))
            theme_group.addAction(action)
            themes.addAction(action)
        menu.addSeparator()
        menu.addAction("Iniciar / pausar (F9)", self.toggle)
        menu.addAction("Dashboard (F4)", self._open_dashboard)
        menu.addSeparator()
        menu.addAction("Calibrar relógio (ESI)", self._calibrate_clock)
        if self.sync_info:
            menu.addAction("Sincronizar agora (Wallet)", self._sync_wallet_now)
        menu.addSeparator()
        menu.addAction("Fechar (Esc)", self.close)
        if global_pos is not None and not global_pos.isNull():
            menu.popup(global_pos)
        return menu

    # --- janela ----------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_from)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_from = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._schedule_closed:
            self._stop_engine()
            self._close_schedule()
            self.closed.emit()
        super().closeEvent(event)
