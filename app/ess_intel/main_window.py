"""Janela principal do ESS-Intel 9.0 (F3): cabeçalho com abas e o Dashboard.

Abas do design aprovado: Dashboard (esta fase), Intel (F4, shell único) e
Configuração (em breve). As pílulas do cabeçalho refletem o estado real da
última leitura do dashboard (Gamelog, Wallet ESI, ponte do intel).
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from evetimer.config.storage import _load_config, update_config

from . import __version__
from . import palette as P
from .dashboard_page import DashboardPage
from .esi_accounts import EsiAccountsDialog

CHIPS_MIN_WIDTH = 1100   # abaixo disso as pílulas somem para o cabeçalho caber
CHIP_COLORS = {"ok": "CONFIRMED", "parcial": "ESTIMATE", "off": "MUTED", "alerta": "HOSTILE"}


class MainWindow(QMainWindow):
    closed = Signal()

    def __init__(self, active_name: str | None = None, active_log: str | None = None,
                 collect=None, parent: QWidget | None = None,
                 intel_source=None) -> None:
        super().__init__(parent)
        self.active_name, self.active_log, self._collect = active_name, active_log, collect
        self._intel_source = intel_source
        self.setWindowTitle("ESS-Intel")
        self.setMinimumSize(800, 560)
        self.resize(1240, 860)
        self.dashboard: DashboardPage | None = None
        self.chips: dict[str, QLabel] = {}
        self._chip_on: dict[str, bool] = {}
        self.esi_dialog: EsiAccountsDialog | None = None
        self._on_top = bool(_load_config().get("main_window_on_top", False))
        if self._on_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._build()
        QShortcut(QKeySequence("F5"), self, activated=lambda: self.dashboard.refresh())
        QShortcut(QKeySequence("Esc"), self, activated=self.close)

    def _build(self) -> None:
        hours = self.dashboard.hours if self.dashboard is not None else None
        if self.dashboard is not None:
            self.dashboard.close_page()
        root = QWidget()
        root.setObjectName("root")
        root.setStyleSheet(f"#root{{background:{P.BG}}}")
        box = QVBoxLayout(root)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._header())
        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(self.active_name, self.active_log, hours=hours,
                                       collect=self._collect,
                                       intel_source=self._intel_source)
        self.dashboard.chips_changed.connect(self.set_chips)
        self.dashboard.add_member_requested.connect(self.open_esi_accounts)
        self.stack.addWidget(self.dashboard)
        box.addWidget(self.stack, 1)
        self.setCentralWidget(root)

    def _header(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("header")
        bar.setStyleSheet(f"#header{{background:{P.PANEL};border-bottom:1px solid {P.BORDER}}}")
        row = QHBoxLayout(bar)
        row.setContentsMargins(24, 12, 24, 12)
        row.setSpacing(10)
        name = QLabel("ESS-Intel")
        name.setFont(P.font(P.TITLE_FONT, 18, 700))
        name.setStyleSheet(f"color:{P.TITLE};background:transparent")
        row.addWidget(name)
        version = QLabel(__version__.split(".dev")[0])
        version.setStyleSheet(f"color:{P.LABEL};background:transparent;font-size:12px")
        row.addWidget(version)
        row.addSpacing(24)
        self.tabs: dict[str, QPushButton] = {}
        for key, label, tip in (("dashboard", "Dashboard", ""),
                                ("intel", "Intel", "A aba Intel chega na próxima fase (F4)."),
                                ("config", "Configuração", "Em breve.")):
            btn = QPushButton(label)
            btn.setFixedHeight(36)
            btn.setFont(P.font(P.TEXT_FONT, 14, 600))
            btn.setEnabled(key == "dashboard")
            btn.setToolTip(tip)
            on = key == "dashboard"
            btn.setStyleSheet(
                f"QPushButton{{border:0;border-radius:6px;padding:0 16px;"
                f"background:{P.BUTTON if on else 'transparent'};"
                f"color:{P.TITLE if on else P.MUTED};"
                f"border-bottom:2px solid {P.CYCLE if on else 'transparent'}}}"
                f"QPushButton:disabled{{color:{P.LABEL}}}")
            self.tabs[key] = btn
            row.addWidget(btn)
        row.addStretch(1)
        for key in ("gamelog", "wallet", "intel"):
            chip = QLabel("")
            chip.setVisible(False)
            chip.setFont(P.font(P.TEXT_FONT, 12, 500))
            self.chips[key] = chip
            row.addWidget(chip)
        self.on_top_btn = QPushButton("Fixar no topo")
        self.on_top_btn.setCheckable(True)
        self.on_top_btn.setChecked(self._on_top)
        self.on_top_btn.setFixedHeight(32)
        self.on_top_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.on_top_btn.setToolTip("Manter a janela principal sempre por cima das outras")
        self.on_top_btn.setStyleSheet(self._on_top_style(self._on_top))
        self.on_top_btn.toggled.connect(self._set_on_top)
        row.addWidget(self.on_top_btn)
        self.esi_btn = QPushButton("Contas ESI")
        self.esi_btn.setFixedHeight(32)
        self.esi_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.esi_btn.setStyleSheet(
            f"QPushButton{{border-radius:6px;padding:0 12px;border:1px solid {P.BUTTON_BORDER};"
            f"background:{P.BUTTON};color:{P.TEXT}}}QPushButton:hover{{border-color:{P.SYNC}}}")
        self.esi_btn.clicked.connect(self.open_esi_accounts)
        row.addWidget(self.esi_btn)
        return bar

    @staticmethod
    def _on_top_style(on: bool) -> str:
        border = P.SYNC if on else P.BUTTON_BORDER
        color = P.TITLE if on else P.TEXT
        return (f"QPushButton{{border-radius:6px;padding:0 12px;border:1px solid {border};"
                f"background:{P.BUTTON};color:{color}}}QPushButton:hover{{border-color:{P.SYNC}}}")

    def _set_on_top(self, on: bool) -> None:
        """Liga/desliga o sempre no topo e guarda a escolha na config do ESS."""
        on = bool(on)
        self._on_top = on
        self.on_top_btn.setStyleSheet(self._on_top_style(on))
        update_config(main_window_on_top=on)
        was_visible, state = self.isVisible(), self.windowState()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)   # esconde a janela
        if was_visible:
            self.show()
            if state != Qt.WindowState.WindowNoState:
                self.setWindowState(state)   # devolve minimizado/maximizado

    def open_esi_accounts(self) -> None:
        """Uma janela Contas ESI por vez; conectar/desconectar relê o dashboard."""
        if self.esi_dialog is None or not shiboken6.isValid(self.esi_dialog):
            self.esi_dialog = EsiAccountsDialog(self.active_name, self)
            self.esi_dialog.changed.connect(lambda: self.dashboard.refresh())
        self.esi_dialog.show()
        self.esi_dialog.raise_()

    def set_chips(self, chips: dict) -> None:
        for key, label in self.chips.items():
            state = chips.get(key)
            self._chip_on[key] = bool(state)
            if not state:
                label.setVisible(False)
                continue
            level, text = state
            color = getattr(P, CHIP_COLORS.get(level, "MUTED"))
            label.setText(f"● {text}")
            label.setStyleSheet(f"color:{P.TEXT};background:transparent;"
                                f"border:1px solid {P.BUTTON_BORDER};border-radius:12px;"
                                f"padding:3px 10px")
            label.setText(f'<span style="color:{color}">●</span> {text}')
        self._show_chips()

    def _show_chips(self) -> None:
        wide = self.width() >= CHIPS_MIN_WIDTH
        for key, label in self.chips.items():
            label.setVisible(wide and self._chip_on.get(key, False))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._show_chips()

    def apply_theme(self) -> None:
        """Tema trocado no cronômetro: reconstrói e repinta a última leitura."""
        raw = getattr(self.dashboard, "_last_raw", None)
        self._build()
        if raw is not None:
            self.dashboard.show_data(*raw)

    def open(self) -> None:
        """F4 de novo traz a mesma janela para frente (nunca abre outra)."""
        first = not self.isVisible() and self.dashboard.last is None and not self.dashboard.loading
        self.show()
        self.raise_()
        self.activateWindow()
        if first:
            self.dashboard.refresh()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.hide()
        self.closed.emit()
        event.ignore()   # fecha = esconde; o app vive enquanto o cronômetro viver

    def shutdown(self) -> None:
        if self.dashboard is not None:
            self.dashboard.close_page()
        self.deleteLater()
