"""Tema da janela (pref `theme`): escuro marinho/ciano ou claro padrão.

O escuro segue a faixa de radar e o mapa: fundo marinho, filetes e títulos
ciano, botões de contorno fino. Aplicado na aplicação inteira (estilo Fusion
+ paleta + folha de estilo), então diálogos e tooltips acompanham. O mapa e a
faixa de radar se pintam sozinhos e são sempre escuros (segundo monitor).

Combos e spinboxes ficam só com a paleta: folha de estilo neles faz o Qt
trocar o desenho nativo e as setinhas somem.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

THEME_DARK = "dark"
THEME_LIGHT = "light"

_ORIGINAL_STYLE = "_eve_intel_original_style"

# cores do tema escuro (mesma família da faixa de radar)
NAVY = QColor(10, 16, 26)
NAVY_DEEP = QColor(6, 11, 19)
NAVY_ALT = QColor(12, 20, 32)
BUTTON = QColor(16, 26, 40)
INK = QColor(214, 228, 242)
INK_DIM = QColor(143, 172, 196)
DISABLED = QColor(88, 104, 122)
CYAN = QColor(79, 209, 255)
HIGHLIGHT = QColor(30, 90, 120)

DARK_QSS = """
QMainWindow, QDialog { background: #0a101a; }
QGroupBox {
    border: 1px solid rgba(79, 209, 255, 60);
    border-radius: 3px;
    margin-top: 14px;
    padding-top: 6px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #4fd1ff;
    font-weight: 600;
}
QPushButton {
    background: #101a28;
    color: #d6e4f2;
    border: 1px solid rgba(79, 209, 255, 90);
    border-radius: 2px;
    padding: 4px 12px;
}
QPushButton:hover { border-color: #4fd1ff; background: #14233a; }
QPushButton:pressed, QPushButton:checked { background: #1a3550; border-color: #4fd1ff; }
QPushButton:disabled { color: #58687a; border-color: rgba(79, 209, 255, 30); }
QLineEdit {
    background: #060b13;
    color: #d6e4f2;
    border: 1px solid rgba(79, 209, 255, 70);
    border-radius: 2px;
    padding: 3px;
}
QLineEdit:focus { border-color: #4fd1ff; }
QHeaderView::section {
    background: #0c1420;
    color: #8facc4;
    border: none;
    border-right: 1px solid rgba(79, 209, 255, 25);
    border-bottom: 1px solid rgba(79, 209, 255, 80);
    padding: 4px 6px;
    font-weight: 600;
}
QTableView, QListWidget {
    background: #060b13;
    alternate-background-color: #0c1420;
    gridline-color: rgba(79, 209, 255, 25);
    border: 1px solid rgba(79, 209, 255, 50);
    selection-background-color: #1e5a78;
    selection-color: #ffffff;
}
QTabWidget::pane { border: 1px solid rgba(79, 209, 255, 60); top: -1px; }
QTabBar::tab {
    background: #0c1420;
    color: #8facc4;
    border: 1px solid rgba(79, 209, 255, 40);
    padding: 5px 14px;
    margin-right: 2px;
}
QTabBar::tab:selected { color: #d6e4f2; border-color: #4fd1ff; border-bottom-color: #0a101a; }
QStatusBar {
    background: #060b13;
    color: #8facc4;
    border-top: 1px solid rgba(79, 209, 255, 50);
}
QStatusBar QLabel { color: #8facc4; }
QSplitter::handle { background: rgba(79, 209, 255, 30); }
QSplitter::handle:hover { background: rgba(79, 209, 255, 90); }
QScrollArea { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: #060b13; width: 10px; margin: 0; }
QScrollBar:horizontal { background: #060b13; height: 10px; margin: 0; }
QScrollBar::handle {
    background: rgba(79, 209, 255, 70);
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:hover { background: rgba(79, 209, 255, 140); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QToolTip {
    background: #0c1420;
    color: #d6e4f2;
    border: 1px solid #4fd1ff;
    padding: 4px;
}
QLabel[hint="true"] { color: #8facc4; }
QLabel[warning="true"] { color: #e6b455; }
"""


CHECK_ICON = Path(__file__).with_name("assets") / "check.svg"
# Marca escura para a caixa preenchida (a de ``CHECK_ICON`` é ciano e some no
# preenchimento ciano do tema do ESS-Intel); setas próprias porque a folha de
# estilo do Qt não desenha as nativas.
CHECK_ON_ACCENT = Path(__file__).with_name("assets") / "check-on-accent.svg"
ARROW_UP = Path(__file__).with_name("assets") / "arrow-up.svg"
ARROW_DOWN = Path(__file__).with_name("assets") / "arrow-down.svg"


def _indicator_qss() -> str:
    """Caixas de seleção visíveis no escuro (o Fusion as desenha quase pretas)."""
    return f"""
QCheckBox::indicator {{
    width: 13px;
    height: 13px;
    border: 1px solid rgba(79, 209, 255, 150);
    border-radius: 2px;
    background: #060b13;
}}
QCheckBox::indicator:hover {{ border-color: #4fd1ff; }}
QCheckBox::indicator:checked {{ image: url("{CHECK_ICON.as_posix()}"); }}
QCheckBox::indicator:disabled {{ border-color: rgba(79, 209, 255, 50); }}
"""


def dark_palette() -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: NAVY,
        QPalette.ColorRole.WindowText: INK,
        QPalette.ColorRole.Base: NAVY_DEEP,
        QPalette.ColorRole.AlternateBase: NAVY_ALT,
        QPalette.ColorRole.Text: INK,
        QPalette.ColorRole.Button: BUTTON,
        QPalette.ColorRole.ButtonText: INK,
        QPalette.ColorRole.BrightText: QColor(255, 255, 255),
        QPalette.ColorRole.Highlight: HIGHLIGHT,
        QPalette.ColorRole.HighlightedText: QColor(255, 255, 255),
        QPalette.ColorRole.ToolTipBase: NAVY_ALT,
        QPalette.ColorRole.ToolTipText: INK,
        QPalette.ColorRole.PlaceholderText: INK_DIM,
        QPalette.ColorRole.Link: CYAN,
        QPalette.ColorRole.LinkVisited: QColor(150, 170, 255),
        QPalette.ColorRole.Light: QColor(40, 60, 84),
        QPalette.ColorRole.Midlight: QColor(28, 44, 62),
        QPalette.ColorRole.Mid: QColor(20, 32, 46),
        QPalette.ColorRole.Dark: QColor(4, 8, 14),
        QPalette.ColorRole.Shadow: QColor(0, 0, 0),
    }
    for role, color in roles.items():
        palette.setColor(role, color)
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, DISABLED)
    return palette


def apply_theme(app: QApplication | None, theme: str) -> str:
    """Aplica o tema; devolve o tema efetivo (desconhecido = escuro)."""
    if app is None:
        return theme
    if app.property(_ORIGINAL_STYLE) is None and not app.styleSheet():
        # lembra o estilo de fábrica (com folha de estilo ativa o Qt devolve um
        # proxy sem nome)
        app.setProperty(_ORIGINAL_STYLE, app.style().name() or "fusion")

    if theme == THEME_LIGHT:
        original = str(app.property(_ORIGINAL_STYLE) or "fusion")
        style = QStyleFactory.create(original) or QStyleFactory.create("fusion")
        app.setStyle(style)
        app.setPalette(style.standardPalette())
        app.setStyleSheet("")
        return THEME_LIGHT

    app.setStyle(QStyleFactory.create("fusion"))
    app.setPalette(dark_palette())
    app.setStyleSheet(DARK_QSS + _indicator_qss())
    return THEME_DARK


__all__ = ["DARK_QSS", "THEME_DARK", "THEME_LIGHT", "apply_theme", "dark_palette"]
