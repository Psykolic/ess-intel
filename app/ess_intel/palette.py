"""Paleta e tipos do design unificado (aprovado em 05/12/2026).

O motor fala em **papéis** (``fg_sync``, ``fg_alerta``...: as chaves do TEMA do
ESS); aqui cada papel vira uma cor do tema ativo. Dois temas com os mesmos
papéis: âmbar para ciclo/ISK, ciano para sincronização/intel, vermelho para
hostil. O **claro é o padrão** da 9.0 (decisão do dono, 05/12/2026); o escuro é
o do design aprovado. A config usa a mesma chave do ESS: ``theme`` =
``"claro"``/``"escuro"``.

As cores ficam como atributos deste módulo (``palette.PANEL``...) e mudam com
``apply_theme``; quem desenha lê na hora de desenhar e reconstrói ao trocar.
"""

from __future__ import annotations

from pathlib import Path

THEMES: dict[str, dict[str, str]] = {
    "escuro": {
        "BG": "#0B1016", "PANEL": "#121A23", "BORDER": "#425468", "TRACK": "#22303E",
        "BUTTON": "#17222D", "BUTTON_BORDER": "#5C7085", "CONTROL_BORDER": "#5C7085",
        "TEXT": "#D7DEE6",
        "TITLE": "#EEF3F8", "TIME": "#F4F7FA", "MUTED": "#9FB0C0", "LABEL": "#7F8C99",
        "CYCLE": "#F2B544", "CYCLE_TEXT": "#F2B544", "ON_CYCLE": "#0B1016",
        "SYNC": "#4FD1FF", "SYNC_TEXT": "#4FD1FF", "HOSTILE": "#FF7A85",
        "CONFIRMED": "#7DCF85", "ESTIMATE": "#E6B455",
        "INTEL_BG": "#2A1A1D", "INTEL_BORDER": "#6B2A31", "INTEL_TEXT": "#FFB3BA",
    },
    # Mesmos papéis; tons escurecidos onde viram texto, para passar 4.5:1 no branco.
    "claro": {
        "BG": "#EEF1F5", "PANEL": "#FFFFFF", "BORDER": "#A9B5C3", "TRACK": "#E3E8EE",
        "BUTTON": "#F3F5F8", "BUTTON_BORDER": "#738496", "CONTROL_BORDER": "#738496",
        "TEXT": "#1E2A36",
        "TITLE": "#0F1B27", "TIME": "#0F1B27", "MUTED": "#566676", "LABEL": "#5F6F80",
        "CYCLE": "#E9A23B", "CYCLE_TEXT": "#8A5600", "ON_CYCLE": "#1E1300",
        "SYNC": "#0A84B8", "SYNC_TEXT": "#006C99", "HOSTILE": "#C2283A",
        "CONFIRMED": "#2C7A3C", "ESTIMATE": "#8F5B00",
        "INTEL_BG": "#FDECEE", "INTEL_BORDER": "#F0B4BC", "INTEL_TEXT": "#A11B2B",
    },
}
DEFAULT_THEME = "claro"

# Papéis do motor -> chave de cor. O número do cronômetro fica neutro até a
# reta final; a cor do tempo restante aparece na barra.
_ROLE_KEYS = {
    "fg_normal": "TIME", "fg_warn": "TIME", "fg_orange": "CYCLE_TEXT", "fg_alerta": "HOSTILE",
    "fg_reset": "SYNC_TEXT", "fg_hint": "MUTED", "fg_status": "MUTED", "fg_text": "TEXT",
    "fg_live": "CONFIRMED", "fg_sync": "SYNC_TEXT", "fg_error": "HOSTILE",
    "btn_danger": "HOSTILE", "accent_alert": "ESTIMATE", "accent_ratando": "CONFIRMED",
    "accent_rating": "SYNC_TEXT",
}
# Selo de confiança: "estimado" (fg_warn) precisa de cor, embora o número seja neutro.
_BADGE_KEYS = {
    "fg_warn": "ESTIMATE", "accent_alert": "ESTIMATE", "fg_orange": "ESTIMATE",
    "fg_live": "CONFIRMED", "fg_normal": "CONFIRMED", "fg_sync": "SYNC",
    "fg_hint": "MUTED", "fg_status": "MUTED", "fg_alerta": "HOSTILE", "fg_error": "HOSTILE",
}

theme_name = DEFAULT_THEME
ROLES: dict[str, str] = {}
# Preenchidos por apply_theme (declarados para leitores e linters).
BG = PANEL = BORDER = TRACK = BUTTON = BUTTON_BORDER = CONTROL_BORDER = ""
TEXT = TITLE = TIME = ""
MUTED = LABEL = CYCLE = CYCLE_TEXT = ON_CYCLE = SYNC = SYNC_TEXT = HOSTILE = ""
CONFIRMED = ESTIMATE = INTEL_BG = INTEL_BORDER = INTEL_TEXT = ""


def theme_from_config(cfg: dict) -> str:
    """Tema salvo na config (chave ``theme`` do ESS); sem escolha, o padrão (claro)."""
    name = cfg.get("theme")
    return name if name in THEMES else DEFAULT_THEME


def apply_theme(name: str | None) -> str:
    """Troca a paleta ativa; devolve o nome aplicado (desconhecido -> padrão)."""
    global theme_name
    theme_name = name if name in THEMES else DEFAULT_THEME
    colors = THEMES[theme_name]
    globals().update(colors)
    ROLES.clear()
    ROLES.update({role: colors[key] for role, key in _ROLE_KEYS.items()})
    return theme_name


def role_color(role: str | None, default: str | None = None) -> str:
    """Cor de um papel no tema ativo; um papel desconhecido (ou já uma cor) passa direto."""
    fallback = default or MUTED
    if not role:
        return fallback
    return ROLES.get(role, role if role.startswith("#") else fallback)


def badge_colors(role: str | None) -> tuple[str, str]:
    """(fundo, texto) do selo de confiança no tema ativo."""
    colors = THEMES[theme_name]
    key = _BADGE_KEYS.get(role or "", "MUTED")
    if theme_name == "escuro":
        return colors[key], colors["BG"]
    # Claro: texto branco no selo; o ciano de preenchimento não dá 4.5:1, o de texto dá.
    return colors["SYNC_TEXT" if key == "SYNC" else key], "#FFFFFF"


apply_theme(DEFAULT_THEME)

TITLE_FONT = ["Space Grotesk", "Segoe UI Semibold", "Segoe UI", "sans-serif"]
TEXT_FONT = ["Inter", "Segoe UI", "sans-serif"]
MONO_FONT = ["JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace"]

FONTS_DIR = Path(__file__).with_name("assets") / "fonts"


def load_fonts() -> list[str]:
    """Registra as fontes empacotadas (OFL) em ``assets/fonts``; devolve as famílias."""
    from PySide6.QtGui import QFontDatabase

    families: list[str] = []
    for path in sorted(FONTS_DIR.glob("*.ttf")):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families


def font(families: list[str], px: int, weight: int = 400):
    from PySide6.QtGui import QFont

    f = QFont()
    f.setFamilies(families)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    # Fontes variáveis (as empacotadas): o peso vem do eixo ``wght``.
    if hasattr(f, "setVariableAxis"):
        f.setVariableAxis(QFont.Tag("wght"), float(weight))
    return f
