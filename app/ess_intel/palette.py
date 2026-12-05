"""Paleta e tipos do design unificado aprovado (05/12/2026).

O motor fala em **papéis** (``fg_sync``, ``fg_alerta``...: as chaves do TEMA do
ESS); aqui cada papel vira uma cor do design novo. Grafite de fundo, âmbar para
ciclo/ISK, ciano para sincronização/intel, vermelho para hostil.
"""

from __future__ import annotations

from pathlib import Path

BG = "#0B1016"
PANEL = "#121A23"
BORDER = "#24313F"
TRACK = "#22303E"
BUTTON = "#17222D"
BUTTON_BORDER = "#2E4052"
TEXT = "#D7DEE6"
TITLE = "#EEF3F8"
TIME = "#F4F7FA"
MUTED = "#9FB0C0"
LABEL = "#7F8C99"
CYCLE = "#F2B544"       # ciclo / ISK
SYNC = "#4FD1FF"        # sincronização / intel
HOSTILE = "#FF7A85"     # hostil / alerta
CONFIRMED = "#7DCF85"   # confirmado (Wallet)
ESTIMATE = "#E6B455"    # estimado
INTEL_BG = "#2A1A1D"
INTEL_BORDER = "#6B2A31"
INTEL_TEXT = "#FFB3BA"

# Papéis do motor -> cor. O número do cronômetro fica claro até a reta final;
# a cor do tempo restante aparece na barra (âmbar) e no número só no fim.
ROLES = {
    "fg_normal": TIME, "fg_warn": TIME, "fg_orange": CYCLE, "fg_alerta": HOSTILE,
    "fg_reset": SYNC, "fg_hint": MUTED, "fg_status": MUTED, "fg_text": TEXT,
    "fg_live": CONFIRMED, "fg_sync": SYNC, "fg_error": HOSTILE,
    "btn_danger": HOSTILE, "accent_alert": ESTIMATE, "accent_ratando": CONFIRMED,
    "accent_rating": SYNC,
}


# Selo de confiança (fundo do selo / ponto do ultra): o número usa ROLES, o
# selo precisa de cor mesmo para "estimado" (fg_warn), que no número é claro.
BADGE_ROLES = {
    "fg_warn": ESTIMATE, "accent_alert": ESTIMATE, "fg_orange": ESTIMATE,
    "fg_live": CONFIRMED, "fg_normal": CONFIRMED, "fg_sync": SYNC,
    "fg_hint": MUTED, "fg_status": MUTED, "fg_alerta": HOSTILE, "fg_error": HOSTILE,
}


def badge_color(role: str | None) -> str:
    return BADGE_ROLES.get(role or "", role_color(role))


def role_color(role: str | None, default: str = MUTED) -> str:
    """Cor de um papel; um papel desconhecido (ou já uma cor) passa direto."""
    if not role:
        return default
    return ROLES.get(role, role if role.startswith("#") else default)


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
