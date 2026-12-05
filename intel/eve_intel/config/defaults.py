"""Valores padrao das preferencias (especificacao, secao 1).

Perfil inicial sugerido: home JZV-F4, alerta sonoro entre 0 e 5 jumps (inclusive).
Nada aqui e obrigatorio — tudo pode ser alterado na janela de configuracao.
"""

from __future__ import annotations

APP_DISPLAY_NAME = "EVE Intel"

# Perfil inicial
DEFAULT_HOME_SYSTEM = "JZV-F4"
DEFAULT_MIN_JUMPS = 0
DEFAULT_MAX_JUMPS = 5

# Canais: vazio = usuario escolhe na primeira execucao (spec: "canais selecionaveis")
DEFAULT_CHANNELS: list[str] = []

# Pasta de logs: None = auto-descoberta (Documentos/EVE/logs) na fase 2A
DEFAULT_LOG_FOLDER: str | None = None

# Audio: None = sem arquivo escolhido (camada de audio usa beep do sistema)
DEFAULT_SOUND_FILE: str | None = None

# Mapa
DEFAULT_MAP_MODE = "proximidade"  # "proximidade" | "regiao"
DEFAULT_REDUCED_MOTION = False

# Expiracao visual do destaque de avistamento (minutos; calibrado no piloto)
DEFAULT_EXPIRY_MINUTES = 30

# Faixa de radar (overlay compacto, so aparece em alerta)
DEFAULT_OVERLAY_ENABLED = True
DEFAULT_OVERLAY_POSITION = "top"       # topo/base x centro/esquerda/direita; "top" = centro
DEFAULT_OVERLAY_HIDE_SECONDS = 12      # some sozinha depois do ultimo alerta
DEFAULT_OVERLAY_OPACITY = 90           # porcentagem (30..100)
DEFAULT_OVERLAY_CLICK_THROUGH = True   # cliques atravessam para o jogo
DEFAULT_OVERLAY_SCREEN = ""            # nome da tela (Qt); vazio = principal
VALID_OVERLAY_POSITIONS = (
    "top", "top-left", "top-right",
    "bottom", "bottom-left", "bottom-right",
)
OVERLAY_HIDE_RANGE = (3, 120)
OVERLAY_OPACITY_RANGE = (30, 100)

# Aparencia e diagnostico
DEFAULT_THEME = "dark"
DEFAULT_LOG_LEVEL = "INFO"

# DOTLAN: importacao automatica do RSS so depois de validar um item real
DOTLAN_AUTO_IMPORT = False

# Formato do vocabulario configuravel (preenchido apos observar os canais reais)
DEFAULT_VOCABULARY: dict[str, object] = {"systems": {}, "aliases": {}}

# Versao do arquivo de prefs (permite migracoes futuras)
PREFS_SCHEMA_VERSION = 1

VALID_MAP_MODES = ("proximidade", "regiao")
VALID_THEMES = ("dark", "light")
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
