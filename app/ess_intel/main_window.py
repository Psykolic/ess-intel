"""Janela principal do ESS-Intel 9.0 (F3/F4c): cabeçalho com abas e as páginas.

Abas do design aprovado: Dashboard, Intel (a própria janela do intel do
serviço, embutida) e Configuração (em breve). As pílulas do cabeçalho refletem
o estado real da última leitura do dashboard (Gamelog, Wallet ESI, ponte do
intel). A janela do intel pertence ao ``IntelService``: nunca é destruída por
esta janela, mesmo quando o tema reconstrói tudo.
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPalette, QShortcut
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
INTEL_SOLUTION = ("Feche o EVE Intel avulso e reabra o ESS-Intel para usar o intel "
                  "aqui. Se o motivo for outro ESS-Intel aberto, feche-o também.")


def _intel_palette() -> QPalette:
    """Paleta do ESS aplicada só à janela embutida (o QApplication não muda)."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: P.BG,
        QPalette.ColorRole.WindowText: P.TEXT,
        QPalette.ColorRole.Base: P.PANEL,
        QPalette.ColorRole.AlternateBase: P.TRACK,
        QPalette.ColorRole.Text: P.TEXT,
        QPalette.ColorRole.Button: P.BUTTON,
        QPalette.ColorRole.ButtonText: P.TEXT,
        QPalette.ColorRole.BrightText: P.TITLE,
        QPalette.ColorRole.Highlight: P.SYNC,
        QPalette.ColorRole.HighlightedText: P.BG if P.theme_name == "escuro" else "#FFFFFF",
        QPalette.ColorRole.ToolTipBase: P.PANEL,
        QPalette.ColorRole.ToolTipText: P.TEXT,
        QPalette.ColorRole.PlaceholderText: P.MUTED,
        QPalette.ColorRole.Link: P.SYNC_TEXT,
        QPalette.ColorRole.LinkVisited: P.SYNC_TEXT,
        QPalette.ColorRole.Light: P.CONTROL_BORDER,
        QPalette.ColorRole.Midlight: P.TRACK,
        QPalette.ColorRole.Mid: P.CONTROL_BORDER,
        QPalette.ColorRole.Dark: P.CONTROL_BORDER,
        QPalette.ColorRole.Shadow: P.BG,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(P.LABEL))
    return palette


def _intel_qss() -> str:
    """Folha de estilo da janela embutida, lida da paleta ativa a cada tema.

    Com uma folha de estilo na janela, o Qt deixa de propagar a paleta dela aos
    filhos: cada um volta à paleta do QApplication (clara no app). Por isso o
    fundo e o texto básicos vêm daqui — inclusive dos viewports e do conteúdo
    das scroll areas (painel de detalhe, tabelas) e dos widgets que só nascem
    depois de a janela ser embutida, como o diálogo Configurar….

    As setas de combo/spinbox e a marca da caixa de seleção são imagens
    próprias: com folha de estilo o Qt para de desenhar as nativas.
    """
    from eve_intel.ui.theme import ARROW_DOWN, ARROW_UP, CHECK_ON_ACCENT

    control, focus = P.CONTROL_BORDER, P.SYNC
    check, up, down = CHECK_ON_ACCENT.as_posix(), ARROW_UP.as_posix(), ARROW_DOWN.as_posix()
    selected_text = P.BG if P.theme_name == "escuro" else "#FFFFFF"
    return (
        f"QMainWindow,QDialog{{background:{P.BG};}}"
        f"QWidget{{background:{P.BG};color:{P.TEXT};}}"
        f"QLabel{{color:{P.TEXT};background:transparent;}}"
        f"QLabel[hint=\"true\"]{{color:{P.MUTED};}}"
        f"QLabel[warning=\"true\"]{{color:{P.ESTIMATE};}}"
        f"QPushButton{{background:{P.BUTTON};color:{P.TEXT};"
        f"border:1px solid {P.BUTTON_BORDER};border-radius:4px;padding:3px 8px;}}"
        f"QPushButton:hover,QPushButton:focus{{border-color:{focus};}}"
        f"QPushButton:pressed,QPushButton:checked{{background:{P.TRACK};}}"
        f"QPushButton:disabled{{color:{P.LABEL};border-color:{P.LABEL};}}"
        f"QGroupBox{{border:1px solid {P.BORDER};border-radius:4px;"
        f"margin-top:10px;padding-top:6px;}}"
        f"QGroupBox::title{{color:{P.TITLE};subcontrol-origin:margin;left:8px;"
        f"padding:0 3px;}}"
        f"QHeaderView::section{{background:{P.PANEL};color:{P.MUTED};border:0;"
        f"border-right:1px solid {P.BORDER};border-bottom:1px solid {P.BORDER};"
        f"padding:4px;font-weight:600;}}"
        f"QTableView,QTableWidget{{background:{P.PANEL};"
        f"alternate-background-color:{P.TRACK};color:{P.TEXT};"
        f"gridline-color:{P.BORDER};border:1px solid {control};"
        f"selection-background-color:{P.SYNC};selection-color:{selected_text};}}"
        f"QTableView:focus,QTableWidget:focus,QListWidget:focus{{"
        f"border-color:{focus};}}"
        f"QStatusBar{{background:{P.PANEL};color:{P.MUTED};"
        f"border-top:1px solid {P.BORDER};}}"
        f"QStatusBar QLabel{{color:{P.MUTED};}}"
        f"QSplitter::handle{{background:{P.BORDER};}}"
        f"QScrollArea{{background:transparent;}}"
        f"QLineEdit,QPlainTextEdit,QTextEdit{{background:{P.PANEL};color:{P.TEXT};"
        f"border:1px solid {control};border-radius:3px;padding:2px 4px;}}"
        f"QLineEdit:focus,QPlainTextEdit:focus,QTextEdit:focus{{"
        f"border-color:{focus};}}"
        f"QLineEdit:disabled,QPlainTextEdit:disabled,QTextEdit:disabled{{"
        f"color:{P.LABEL};border-color:{P.LABEL};}}"
        f"QComboBox{{background:{P.BUTTON};color:{P.TEXT};"
        f"border:1px solid {control};border-radius:4px;padding:2px 18px 2px 6px;}}"
        f"QComboBox:hover,QComboBox:focus{{border-color:{focus};}}"
        f"QComboBox:disabled{{color:{P.LABEL};border-color:{P.LABEL};}}"
        f"QComboBox::drop-down{{subcontrol-origin:padding;"
        f"subcontrol-position:top right;width:18px;"
        f"border-left:1px solid {control};background:{P.BUTTON};"
        f"border-top-right-radius:4px;border-bottom-right-radius:4px;}}"
        f"QComboBox::down-arrow{{image:url(\"{down}\");width:10px;height:10px;}}"
        f"QComboBox QAbstractItemView{{background:{P.PANEL};color:{P.TEXT};"
        f"border:1px solid {control};"
        f"selection-background-color:{P.SYNC};selection-color:{selected_text};}}"
        f"QAbstractSpinBox{{background:{P.PANEL};color:{P.TEXT};"
        f"border:1px solid {control};border-radius:3px;padding:1px 4px;}}"
        f"QAbstractSpinBox:hover,QAbstractSpinBox:focus{{border-color:{focus};}}"
        f"QAbstractSpinBox:disabled{{color:{P.LABEL};border-color:{P.LABEL};}}"
        f"QAbstractSpinBox::up-button{{subcontrol-origin:border;"
        f"subcontrol-position:top right;width:16px;border-left:1px solid {control};"
        f"background:{P.BUTTON};border-top-right-radius:3px;}}"
        f"QAbstractSpinBox::down-button{{subcontrol-origin:border;"
        f"subcontrol-position:bottom right;width:16px;border-left:1px solid {control};"
        f"background:{P.BUTTON};border-bottom-right-radius:3px;}}"
        f"QAbstractSpinBox::up-arrow{{image:url(\"{up}\");width:9px;height:9px;}}"
        f"QAbstractSpinBox::down-arrow{{image:url(\"{down}\");width:9px;height:9px;}}"
        f"QCheckBox,QRadioButton{{background:transparent;color:{P.TEXT};"
        f"spacing:6px;padding:1px;border:1px solid transparent;"
        f"border-radius:3px;}}"
        f"QCheckBox:disabled,QRadioButton:disabled{{color:{P.LABEL};}}"
        f"QCheckBox::indicator,QRadioButton::indicator{{width:13px;height:13px;"
        f"border:1px solid {control};background:{P.PANEL};}}"
        f"QCheckBox::indicator{{border-radius:2px;}}"
        f"QRadioButton::indicator{{border-radius:7px;}}"
        f"QCheckBox::indicator:hover,QRadioButton::indicator:hover{{"
        f"border-color:{focus};}}"
        f"QCheckBox::indicator:checked{{background:{P.SYNC};"
        f"border-color:{P.SYNC};image:url(\"{check}\");}}"
        f"QRadioButton::indicator:checked{{"
        f"background:qradialgradient(cx:0.5,cy:0.5,radius:0.5,fx:0.5,fy:0.5,"
        f"stop:0 {P.SYNC},stop:0.45 {P.SYNC},stop:0.55 {P.PANEL},stop:1 {P.PANEL});"
        f"border-color:{P.SYNC};}}"
        f"QCheckBox::indicator:disabled,QRadioButton::indicator:disabled{{"
        f"border-color:{P.LABEL};background:{P.PANEL};}}"
        f"QCheckBox::indicator:checked:disabled{{background:{P.LABEL};"
        f"border-color:{P.LABEL};}}"
        f"QRadioButton::indicator:checked:disabled{{"
        f"background:qradialgradient(cx:0.5,cy:0.5,radius:0.5,fx:0.5,fy:0.5,"
        f"stop:0 {P.LABEL},stop:0.45 {P.LABEL},stop:0.55 {P.PANEL},stop:1 {P.PANEL});"
        f"border-color:{P.LABEL};}}"
        f"QCheckBox::indicator:focus,QRadioButton::indicator:focus{{"
        f"border:2px solid {focus};}}"
        f"QCheckBox:focus,QRadioButton:focus{{border-color:{focus};}}"
        f"QListWidget{{background:{P.PANEL};color:{P.TEXT};"
        f"border:1px solid {control};}}"
        f"QListWidget::item:selected{{background:{P.SYNC};color:{selected_text};}}"
        f"QTabWidget::pane{{border:1px solid {P.BORDER};}}"
        f"QTabBar::tab{{background:{P.PANEL};color:{P.MUTED};"
        f"border:1px solid {control};padding:4px 10px;}}"
        f"QTabBar::tab:hover{{color:{P.TEXT};border-color:{focus};}}"
        f"QTabBar::tab:selected{{background:{P.BG};color:{P.TITLE};"
        f"border-color:{control};border-bottom-color:{P.BG};}}"
        f"QTabBar::tab:disabled{{color:{P.LABEL};border-color:{P.LABEL};}}"
        f"QScrollBar:vertical{{background:{P.BG};width:10px;margin:0;}}"
        f"QScrollBar:horizontal{{background:{P.BG};height:10px;margin:0;}}"
        f"QScrollBar::handle{{background:{P.CONTROL_BORDER};border-radius:4px;"
        f"min-height:24px;min-width:24px;}}"
        f"QScrollBar::add-line,QScrollBar::sub-line{{width:0;height:0;}}"
        f"QScrollBar::add-page,QScrollBar::sub-page{{background:none;}}"
    )


class MainWindow(QMainWindow):
    closed = Signal()

    def __init__(self, active_name: str | None = None, active_log: str | None = None,
                 collect=None, parent: QWidget | None = None,
                 intel_source=None, intel_service=None) -> None:
        super().__init__(parent)
        self.active_name, self.active_log, self._collect = active_name, active_log, collect
        self._intel_source = intel_source
        self._intel_service = intel_service
        self._intel_window = None       # referência viva mesmo após o serviço soltar
        self.intel_notice: QLabel | None = None
        self.current_tab = "dashboard"
        self.tab_pages: dict[str, QWidget] = {}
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
        QShortcut(QKeySequence("F5"), self, activated=self._refresh_dashboard_if_visible)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)

    def _build(self) -> None:
        hours = self.dashboard.hours if self.dashboard is not None else None
        if self.dashboard is not None:
            self.dashboard.close_page()
        # A janela do intel é do IntelService: sai do stacked antigo antes de o
        # novo central widget apagar a árvore, e volta inteira (mesma instância,
        # pipeline rodando, seleção) no stacked novo.
        intel_window = self._embedded_intel_window()
        if intel_window is not None:
            intel_window.setParent(None)
            intel_window.hide()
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
        self.tab_pages = {"dashboard": self.dashboard}
        self.intel_notice = None
        if intel_window is not None:
            self.stack.addWidget(intel_window)
            self.tab_pages["intel"] = intel_window
            self._intel_window = intel_window
        else:
            notice = self._intel_notice_page()
            self.stack.addWidget(notice)
            self.tab_pages["intel"] = notice
        box.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self._show_tab(self.current_tab)
        if intel_window is not None:
            # Depois de reencaixar: o QStackedWidget/central widget reaplica a
            # paleta herdada e apagaria a do ESS se ela fosse posta antes.
            self._style_intel_window(intel_window)

    def _embedded_intel_window(self):
        """A janela viva do serviço, se houver (nunca cria segunda instância)."""
        candidate = None
        if self._intel_service is not None:
            candidate = self._intel_service.window
        if candidate is None:
            candidate = self._intel_window
        if candidate is not None and shiboken6.isValid(candidate):
            self._intel_window = candidate
            return candidate
        self._intel_window = None
        return None

    @staticmethod
    def _style_intel_window(window: QWidget) -> None:
        """Tema do ESS na janela embutida, sem tocar no QApplication nem no avulso."""
        # A folha primeiro, a paleta depois: o Qt repolimenta e descartaria a
        # paleta se ela viesse antes (o QApplication segue intocado).
        window.setStyleSheet(_intel_qss())
        window.setPalette(_intel_palette())
        status = window.statusBar() if hasattr(window, "statusBar") else None
        if status is not None:
            status.setSizeGripEnabled(False)
            # A lista longa de fontes não cabe na aba de 800 px e, encolhida
            # pelo QSizePolicy.Ignored, sumia inteira. A janela do intel já tem
            # uma linha curta (`live_status`, com o texto completo no tooltip);
            # a lista completa fica só no intel avulso.
            sde_status = getattr(window, "sde_status", None)
            if sde_status is not None:
                sde_status.hide()

    def _intel_notice_page(self) -> QWidget:
        """Aba Intel sem intel no app: motivo do serviço e como resolver."""
        page = QWidget()
        page.setObjectName("intelNotice")
        page.setStyleSheet(f"#intelNotice{{background:{P.BG}}}")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.addStretch(1)
        reason = ""
        if self._intel_service is not None:
            reason = (self._intel_service.reason or "").strip()
        text = "Intel não está rodando neste app."
        if reason:
            text += f"\n{reason}"
        text += f"\n{INTEL_SOLUTION}"
        self.intel_notice = QLabel(text)
        self.intel_notice.setObjectName("intelNoticeText")
        self.intel_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.intel_notice.setWordWrap(True)
        self.intel_notice.setFont(P.font(P.TEXT_FONT, 14))
        self.intel_notice.setStyleSheet(f"color:{P.TEXT};background:transparent")
        layout.addWidget(self.intel_notice)
        layout.addStretch(1)
        return page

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
                                ("intel", "Intel", "Mapa, feed e alertas do intel no app."),
                                ("config", "Configuração", "Em breve.")):
            btn = QPushButton(label)
            btn.setFixedHeight(36)
            btn.setFont(P.font(P.TEXT_FONT, 14, 600))
            btn.setEnabled(key != "config")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, k=key: self.show_tab(k))
            self.tabs[key] = btn
            row.addWidget(btn)
        self._style_tabs()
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
            f"background:{P.BUTTON};color:{P.TEXT}}}"
            f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}")
        self.esi_btn.clicked.connect(self.open_esi_accounts)
        row.addWidget(self.esi_btn)
        return bar

    def _style_tabs(self) -> None:
        for key, btn in self.tabs.items():
            on = key == self.current_tab and btn.isEnabled()
            btn.setStyleSheet(
                f"QPushButton{{border:0;border-radius:6px;padding:0 16px;"
                f"background:{P.BUTTON if on else 'transparent'};"
                f"color:{P.TITLE if on else P.MUTED};"
                f"border-bottom:2px solid {P.CYCLE if on else 'transparent'}}}"
                f"QPushButton:hover{{color:{P.TEXT}}}"
                f"QPushButton:focus{{color:{P.TITLE};"
                f"border-bottom:2px solid {P.SYNC}}}"
                f"QPushButton:disabled{{color:{P.LABEL}}}")

    def show_tab(self, key: str) -> None:
        """Troca a página visível (Dashboard ou Intel) e acompanha o estilo."""
        if key not in self.tab_pages or not self.tabs[key].isEnabled():
            return
        self.current_tab = key
        self.stack.setCurrentWidget(self.tab_pages[key])
        self._style_tabs()

    def _show_tab(self, key: str) -> None:
        self.show_tab(key if key in self.tab_pages else "dashboard")

    def _refresh_dashboard_if_visible(self) -> None:
        """F5 só relê o Dashboard quando ele é a aba visível."""
        if self.current_tab == "dashboard" and self.dashboard is not None:
            self.dashboard.refresh()

    @staticmethod
    def _on_top_style(on: bool) -> str:
        border = P.SYNC if on else P.BUTTON_BORDER
        color = P.TITLE if on else P.TEXT
        return (f"QPushButton{{border-radius:6px;padding:0 12px;border:1px solid {border};"
                f"background:{P.BUTTON};color:{color}}}"
                f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}")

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
        # Solta a janela do intel da árvore antes do deleteLater: quem a para é
        # o IntelService (nunca "QThread destroyed while running"/objeto apagado).
        intel_window = self._embedded_intel_window()
        if intel_window is not None:
            intel_window.setParent(None)
            intel_window.hide()
        self.deleteLater()
