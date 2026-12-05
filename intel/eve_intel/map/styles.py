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
COLOR_BACKGROUND = (7, 12, 20)
COLOR_GRID = (79, 209, 255)          # alpha baixo no consumo
COLOR_EDGE = (58, 104, 132)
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
COLOR_CELL = (10, 18, 30)            # interior do hexágono (quase o fundo)
COLOR_CELL_BORDER = (58, 104, 132)
COLOR_GATE_FACE = (150, 214, 255)    # face comum acesa de um stargate
COLOR_GATE_DASH = (150, 214, 255)    # tracejado: mesma cor da face acesa
COLOR_SKY_STAR = (214, 231, 255)     # estrelas do fundo (opacidade no consumo)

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
# Hexágonos (grade do mapa)                                               #
# ---------------------------------------------------------------------- #

HEX_RADIUS = 50.0                    # centro → vértice (pointy-top)
HEX_STAR_SIZE = 9.0
HEX_STAR_Y = -20.0
HEX_HOME_STAR_SIZE = 11.0            # home: uma única estrela central, maior
HEX_NAME_FONT = 15                   # unidades de cena
HEX_NAME_Y = 0.0
HEX_JUMPS_FONT = 11
HEX_JUMPS_Y = 18.0
HEX_TEXT_WIDTH = 76.0                # largura máxima do nome dentro da célula
HEX_PULSE_MAX = 40.0                 # < apótema (√3/2·R ≈ 43,3): o vizinho não corta
GATE_FACE_WIDTH = 3.0
GATE_DASH_WIDTH = 1.6                # px de tela (traço cosmético, não encolhe)
GATE_DASH_ALPHA = 210

# fundo: céu estrelado gerado em código (semente fixa, sem imagem externa)
SKY_SEED = 20261205
SKY_AREA_PER_STAR = 2400.0           # unidades de cena² por estrela
SKY_STAR_MIN_RADIUS = 0.7
SKY_STAR_MAX_RADIUS = 2.1
SKY_STAR_ALPHA_MIN = 35
SKY_STAR_ALPHA_MAX = 165
HEX_GRID_ALPHA = 10                  # grade hexagonal bem fraca
HEX_GRID_MIN_PX = 8.0                # abaixo disso (zoom afastado) a grade some

Z_DASH = -2.0                        # tracejados passam por baixo das células
Z_NODE = 0.0
Z_FACE = 1.0                         # face acesa acima da borda da célula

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
