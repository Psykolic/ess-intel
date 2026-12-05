"""Janela principal do ESS-Intel 9.0 (F3): cabeçalho com abas e o Dashboard.

Abas do design aprovado: Dashboard (esta fase), Intel (F4, shell único) e
Configuração (em breve). As pílulas do cabeçalho refletem o estado real da
última leitura do dashboard (Gamelog, Wallet ESI, ponte do intel).
"""

from __future__ import annotations

from PySide6.QtCore import Signal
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

from . import __version__
from . import palette as P
from .dashboard_page import DashboardPage

CHIP_COLORS = {"ok": "CONFIRMED", "parcial": "ESTIMATE", "off": "MUTED", "alerta": "HOSTILE"}


class MainWindow(QMainWindow):
    closed = Signal()

    def __init__(self, active_name: str | None = None, active_log: str | None = None,
                 collect=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.active_name, self.active_log, self._collect = active_name, active_log, collect
        self.setWindowTitle("ESS-Intel")
        self.setMinimumSize(800, 560)
        self.resize(1240, 860)
        self.dashboard: DashboardPage | None = None
        self.chips: dict[str, QLabel] = {}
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
                                       collect=self._collect)
        self.dashboard.chips_changed.connect(self.set_chips)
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
        return bar

    def set_chips(self, chips: dict) -> None:
        for key, label in self.chips.items():
            state = chips.get(key)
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
            label.setVisible(True)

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
