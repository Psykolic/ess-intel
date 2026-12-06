"""Tema claro (padrão da 9.0) e escuro: escolha, troca e contraste."""

from __future__ import annotations

import pytest

from ess_intel import palette as P
from ess_intel.timer_window import TimerWindow


def luminance(hex_color: str) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("name", sorted(P.THEMES))
def test_control_borders_separators_and_text_pass_wcag(name):
    """Metas do dono: contorno de controle 3:1, separador 1.8:1, texto 4.5:1."""
    c = P.THEMES[name]
    for surface in ("BG", "PANEL", "BUTTON"):
        bg = c[surface]
        for role in ("CONTROL_BORDER", "BUTTON_BORDER", "SYNC"):
            assert contrast(c[role], bg) >= 3.0, (name, role, surface)
        assert contrast(c["BORDER"], bg) >= 1.8, (name, "BORDER", surface)
        for role in ("TEXT", "TITLE", "MUTED", "LABEL"):
            assert contrast(c[role], bg) >= 4.5, (name, role, surface)
        # Desabilitado continua legível (3:1) e diferente do texto habilitado.
        assert contrast(c["LABEL"], bg) >= 3.0, (name, "LABEL", surface)
    assert c["LABEL"] != c["TEXT"]
    assert contrast(c["LABEL"], c["TEXT"]) >= 1.5, name


@pytest.mark.parametrize("name", sorted(P.THEMES))
def test_text_colors_pass_aa_on_their_background(name):
    c = P.THEMES[name]
    for key in ("TEXT", "TITLE", "TIME", "MUTED", "CYCLE_TEXT", "SYNC_TEXT", "HOSTILE",
                "CONFIRMED", "ESTIMATE"):
        assert contrast(c[key], c["PANEL"]) >= 4.5, (name, key)
    assert contrast(c["INTEL_TEXT"], c["INTEL_BG"]) >= 4.5, name
    assert contrast(c["ON_CYCLE"], c["CYCLE"]) >= 4.5, name
    P.apply_theme(name)
    for role in ("fg_warn", "fg_live", "fg_sync", "fg_hint", "fg_alerta", "accent_alert"):
        fill, ink = P.badge_colors(role)
        assert contrast(ink, fill) >= 4.5, (name, role)


def test_light_is_the_default():
    assert P.DEFAULT_THEME == "claro"
    assert P.theme_from_config({}) == "claro"
    assert P.theme_from_config({"theme": "bogus"}) == "claro"
    assert P.theme_from_config({"theme": "escuro"}) == "escuro"


def test_window_without_choice_opens_light(qapp):
    window = TimerWindow(None, {}, start=False)
    assert P.theme_name == "claro"
    assert P.PANEL == "#FFFFFF"
    window.close()


def test_window_honours_saved_dark_theme(qapp):
    window = TimerWindow(None, {"theme": "escuro"}, start=False)
    assert P.theme_name == "escuro"
    assert P.THEMES["escuro"]["PANEL"] == P.PANEL
    window.close()


def test_switching_theme_persists_and_rebuilds(qapp, monkeypatch):
    saved = {}
    monkeypatch.setattr("ess_intel.timer_window.update_config", lambda **kw: saved.update(kw))
    window = TimerWindow({"name": "Piloto", "path": None}, {}, start=False)
    window.show()
    window._status("ciclo", "fg_sync")
    old_panel = window.panel
    window._set_theme("escuro")
    qapp.processEvents()
    assert saved == {"theme": "escuro"}
    assert window.panel is not old_panel
    assert P.THEMES["escuro"]["SYNC_TEXT"].lower() in window.status_label.styleSheet().lower()
    assert window.status_label.full_text() == "ciclo"
    menu = window._show_menu(None)
    themes = next(a.menu() for a in menu.actions() if a.text() == "Tema")
    assert [(a.text(), a.isChecked()) for a in themes.actions()] == [
        ("Claro", False), ("Escuro", True)]
    window.close()
