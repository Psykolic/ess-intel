"""EVE Timer: config.theme."""


TEMA = {
    "bg": "#0d1117", "bg_header": "#010409", "bg_header_accent": "#161b22",
    "card_bg": "#161b22", "card_hover": "#1f242c", "card_sel": "#1f6feb",
    "progress_bg": "#21262d", "progress_glow": "#2d333b",
    "fg_normal": "#7ee787", "fg_warn": "#d29922", "fg_orange": "#f0883e",
    "fg_alerta": "#ff7b72", "fg_reset": "#79c0ff", "fg_hint": "#8b949e",
    "fg_text": "#e6edf3", "fg_sync": "#d2a8ff", "fg_live": "#3fb950",
    "fg_status": "#8b949e", "fg_error": "#f85149",
    "btn_start": "#238636", "btn_start_h": "#2ea043",
    "btn_pause": "#d29922", "btn_pause_h": "#e3b341",
    "btn_reset": "#21262d", "btn_reset_h": "#30363d",
    "btn_sync": "#8957e5", "btn_sync_h": "#a371f7",
    "btn_danger": "#f85149",
    "accent_ratando": "#3fb950", "accent_rating": "#a371f7", "accent_alert": "#f0883e",
    "pill_bg": "#161b22", "pill_border": "#30363d",
}


TEMA_CLARO = {
    "bg": "#f8f8f8", "bg_header": "#e2e8f0", "bg_header_accent": "#cbd5e0",
    "card_bg": "#ffffff", "card_hover": "#f0f5f7", "card_sel": "#bfdbfe",
    "progress_bg": "#f1f5f9", "progress_glow": "#e2e8f0",
    "fg_normal": "#059669", "fg_warn": "#d97706", "fg_orange": "#ea5c00",
    "fg_alerta": "#dc2626", "fg_reset": "#2563eb", "fg_hint": "#64748b",
    "fg_text": "#1e293b", "fg_sync": "#9333ea", "fg_live": "#059669",
    "fg_status": "#64748b", "fg_error": "#dc2626",
    "btn_start": "#059669", "btn_start_h": "#10b981",
    "btn_pause": "#d97706", "btn_pause_h": "#f59e0b",
    "btn_reset": "#2563eb", "btn_reset_h": "#3b82f6",
    "btn_sync": "#9333ea", "btn_sync_h": "#a855f7",
    "btn_danger": "#dc2626",
    "accent_ratando": "#059669", "accent_rating": "#a855f7", "accent_alert": "#ea5c00",
    "pill_bg": "#ffffff", "pill_border": "#cbd5e0",
}


def tema(nome=None):
    """'claro' devolve TEMA_CLARO; qualquer outro valor devolve TEMA."""
    if nome == "claro":
        return TEMA_CLARO
    return TEMA