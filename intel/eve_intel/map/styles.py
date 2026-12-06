"""Estilos e níveis de detalhe do mapa.

Sem dependência de Qt de propósito: as decisões visuais (cores, tamanhos,
limites de LOD) ficam testáveis sem interface e são convertidas para QPen/QBrush
nos itens. Tema escuro por padrão (segundo monitor durante o jogo).
"""

from __future__ import annotations

# ---------------------------------------------------------------------- #
# Cores (RGB; alpha definido no consumo)                                  #
# ---------------------------------------------------------------------- #

# paleta alinhada à faixa de radar: azul-marinho profundo + ciano
COLOR_BACKGROUND = (5, 8, 15)        # base do fundo do mapa (nebulosa)
COLOR_EDGE = (58, 104, 132)          # linhas retas dos stargates
COLOR_EDGE_INTERREGION = (96, 104, 128)
COLOR_LABEL = (226, 242, 255)
COLOR_LABEL_DIM = (150, 176, 198)
COLOR_LABEL_JUMPS = (79, 209, 255)
COLOR_LABEL_BACK = (7, 12, 20)       # fundo do rótulo: as linhas passam por trás
COLOR_HOME = (255, 196, 66)
COLOR_HOVER_RING = (79, 209, 255)
COLOR_SELECT_RING = (235, 240, 250)
COLOR_PULSE_RING = (255, 128, 92)
COLOR_UNREACHABLE = (128, 128, 128)
COLOR_BOX = (14, 27, 43)             # interior da caixa do sistema
COLOR_BOX_PULSE = (58, 22, 15)       # fundo avermelhado enquanto o sistema pulsa

# segurança → cor do nó
COLOR_NULLSEC = (196, 76, 76)
COLOR_LOWSEC = (203, 168, 74)
COLOR_HIGHSEC = (86, 165, 96)
COLOR_UNKNOWN = (110, 116, 128)

# ---------------------------------------------------------------------- #
# Tamanhos                                                                #
# ---------------------------------------------------------------------- #

NODE_RADIUS_BASE = 5.5
NODE_RADIUS_HOME = 7.5
PULSE_RING_MAX = 26.0
EDGE_WIDTH = 1.1
EDGE_WIDTH_MIN = 0.6
HOME_STAR_SIZE = 16.0
# rótulos em pixels de TELA (constantes em qualquer zoom; antes encolhiam
# junto com a cena e ficavam ilegíveis no enquadramento padrão ~0,6)
LABEL_PX = 11
LABEL_HOME_PX = 12
LABEL_GAP_PX = 6
LABEL_MAX_PX = 190

# ---------------------------------------------------------------------- #
# Fundo do mapa: nebulosa + holograma tático (opção D, 05/12)             #
# ---------------------------------------------------------------------- #

COLOR_TACTICAL = (79, 209, 255)      # ciano dos anéis, raios e hexágonos

BACKGROUND_NEBULA_SEED = 7
BACKGROUND_NEBULA_PUFFS = 26
BACKGROUND_PUFF_RADIUS = (0.03, 0.09)   # fração da largura da viewport
# (fração x, fração y, raio em fração da largura, RGB, alfa)
BACKGROUND_NEBULA = (
    (0.16, 0.30, 0.34, (92, 52, 140), 78),
    (0.30, 0.62, 0.26, (30, 90, 150), 62),
    (0.82, 0.72, 0.38, (20, 110, 130), 66),
    (0.74, 0.18, 0.24, (150, 60, 60), 48),
    (0.55, 0.48, 0.40, (30, 50, 110), 42),
)

BACKGROUND_STAR_SEED = 20261205
BACKGROUND_STAR_COUNT = 260
BACKGROUND_BIG_STAR_PROBABILITY = 0.02
BACKGROUND_BIG_STAR_RADIUS = (1.3, 1.9)
BACKGROUND_SMALL_STAR_RADIUS = (0.4, 1.0)
BACKGROUND_STAR_COLORS = ((214, 231, 255), (255, 236, 214), (180, 205, 255))
BACKGROUND_STAR_ALPHA = (50, 190)

BACKGROUND_TACTICAL_CLOUD = (0.5, 0.5, 0.62, (14, 52, 78), 90)
BACKGROUND_HEX_RADIUS = 34
BACKGROUND_HEX_ALPHA = 17

BACKGROUND_RING_RADII = (110, 220, 330, 440, 550)
BACKGROUND_RING_ALPHA = 46
BACKGROUND_RING_ALPHA_STEP = 6
BACKGROUND_RING_WIDTH = 1.2
BACKGROUND_RAY_LENGTH = 600
BACKGROUND_RAY_ALPHA = 24
BACKGROUND_RAY_WIDTH = 1

BACKGROUND_VIGNETTE_SCALE = 0.72
BACKGROUND_VIGNETTE_INNER = 0.45
BACKGROUND_VIGNETTE_ALPHA = 170

# ---------------------------------------------------------------------- #
# Caixas (desenho estilo Dotlan)                                          #
# ---------------------------------------------------------------------- #

BOX_CORNER_RADIUS = 8.0
BOX_BORDER_WIDTH = 1.5
BOX_HOME_BORDER_WIDTH = 3.0
BOX_SELECT_WIDTH = 3.5
BOX_HOVER_WIDTH = 3.5
BOX_NAME_FONT = 15                   # unidades de cena, em negrito
BOX_NAME_Y = -9.0
BOX_JUMPS_FONT = 13
BOX_JUMPS_Y = 10.0
BOX_TEXT_WIDTH = 84.0                # largura máxima do texto dentro da caixa
BOX_PULSE_START = 2.0                # anel começa colado na caixa
BOX_PULSE_SPREAD = 10.0              # anel expande até esta folga (cabe no vão)
GATE_LINE_WIDTH = 1.2                # linha reta fina entre os centros

# rota destacada: acima dos stargates e abaixo das caixas
ROUTE_LINE_WIDTH = 2.6              # píxeis de tela (cosmética)
COLOR_ROUTE_SELECT = (235, 240, 250)   # seleção: branca
COLOR_ROUTE_SIGHTING = (255, 128, 92)  # avistamento: laranja
Z_ROUTE = -0.5

Z_EDGE = -1.0                        # stargates passam por baixo das caixas
Z_NODE = 0.0

# ---------------------------------------------------------------------- #
# Níveis de detalhe (LOD) por zoom                                        #
# ---------------------------------------------------------------------- #

EDGE_VISIBLE_ZOOM = 0.30
NODE_VISIBLE_ZOOM = 0.12
# o enquadramento padrão projeta o mapa em 1000 unidades (DISPLAY_SPAN) numa
# área de ~600–1000 px → zoom ~0,6–1,0; os nomes precisam aparecer já nele
# (conferido com o SDE real: P-UCRP, 28 sistemas, fit em 0,645)
LABEL_VISIBLE_ZOOM = 0.5
LABEL_PRIORITY_ZOOM = 1.6

PULSE_DURATION_MS = 900
PULSE_STATIC_DURATION_MS = 4000

MIN_ZOOM = 0.08                      # roda do mouse: afasta até aqui
MIN_FIT_ZOOM = 0.75                  # enquadramento automático: nome >= 11 px
MAX_ZOOM = 8.0
ZOOM_WHEEL_FACTOR = 1.0015 ** 120  # passo por notch da roda


def security_color(security: float | None) -> tuple[int, int, int]:
    """Cor do nó pelo status de segurança (EVE: >= 0.45 highsec, > 0 lowsec)."""
    if security is None:
        return COLOR_UNKNOWN
    if security >= 0.45:
        return COLOR_HIGHSEC
    if security > 0.0:
        return COLOR_LOWSEC
    return COLOR_NULLSEC


def node_radius(zoom: float, *, is_home: bool = False) -> float:
    """Raio do nó no espaço de cena: cresce pouco com o zoom (evita confete)."""
    base = NODE_RADIUS_HOME if is_home else NODE_RADIUS_BASE
    growth = 1.0 + min(zoom - 1.0, 3.0) * 0.12 if zoom > 1.0 else 1.0
    return base * max(growth, 0.85)


def edge_width(zoom: float) -> float:
    """Largura da aresta; afinada quando afastado."""
    if zoom >= 1.0:
        return EDGE_WIDTH
    return max(EDGE_WIDTH_MIN, EDGE_WIDTH * zoom)


def show_edges(zoom: float) -> bool:
    return zoom >= EDGE_VISIBLE_ZOOM


def show_nodes(zoom: float) -> bool:
    return zoom >= NODE_VISIBLE_ZOOM


def show_labels(zoom: float) -> bool:
    return zoom >= LABEL_VISIBLE_ZOOM


def is_label_priority(zoom: float) -> bool:
    """Zoom alto o suficiente para rotular todos os nós visíveis."""
    return zoom >= LABEL_PRIORITY_ZOOM


def clamp_zoom(zoom: float) -> float:
    return max(MIN_ZOOM, min(MAX_ZOOM, zoom))


def with_alpha(rgb: tuple[int, int, int], alpha: int) -> tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], alpha)
