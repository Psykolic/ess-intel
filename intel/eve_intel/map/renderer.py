"""Layout do mapa: quais sistemas/arestas entram em cada modo de visualização.

Regras (especificação seção 2 — fonte SDE):

- "Calcular distâncias por busca em largura no grafo completo ... antes de
  aplicar o recorte visual": o recorte aqui é só de exibição; as distâncias vêm
  do grafo completo (fase 1A).
- Modo **proximidade**: sistemas a até `max_jumps` (faixa sonora) + folga
  (`padding`, padrão 2) jumps do home; sistemas sem rota por gates ficam fora
  (não há distância para posicionar).
- Modo **região**: todos os sistemas da região do home (alcance visual amplo,
  som continua restrito à faixa).
- Arestas: só as que ligam dois sistemas visíveis (sem Linhas soltas no vazio).
"""

from __future__ import annotations

from dataclasses import dataclass

MODE_PROXIMIDADE = "proximidade"
MODE_REGIAO = "regiao"
VALID_MODES = (MODE_PROXIMIDADE, MODE_REGIAO)

DEFAULT_PADDING = 2
DEFAULT_SPAN = 100.0  # região de um único sistema: evita bounds degenerados


@dataclass(frozen=True)
class LayoutNode:
    system_id: int
    name: str
    region_id: int
    x: float
    y: float
    security: float | None
    distance: int | None
    is_home: bool
    region_name: str = ""


@dataclass(frozen=True)
class LayoutEdge:
    from_system: int
    to_system: int


@dataclass(frozen=True)
class Bounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_y - self.min_y

    @property
    def center(self) -> tuple[float, float]:
        return ((self.min_x + self.max_x) / 2.0, (self.min_y + self.max_y) / 2.0)

    def padded(self, margin: float) -> Bounds:
        return Bounds(
            self.min_x - margin,
            self.min_y - margin,
            self.max_x + margin,
            self.max_y + margin,
        )


@dataclass(frozen=True)
class MapLayout:
    nodes: tuple[LayoutNode, ...]
    edges: tuple[LayoutEdge, ...]
    home_id: int
    mode: str
    bounds: Bounds
    excluded_unreachable: int = 0

    def node(self, system_id: int) -> LayoutNode | None:
        for node in self.nodes:
            if node.system_id == system_id:
                return node
        return None


def build_layout(
    systems: dict[int, LayoutNode],
    gates: tuple[tuple[int, int], ...],
    home_id: int,
    *,
    mode: str = MODE_PROXIMIDADE,
    max_jumps: int = 5,
    padding: int = DEFAULT_PADDING,
) -> MapLayout:
    """Calcula o layout de exibição para o modo pedido.

    `systems` recebe nós já resolvidos (com distância e região); `gates` são
    pares de IDs do grafo completo.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"modo de mapa invalido: {mode!r} (use {list(VALID_MODES)})")
    if home_id not in systems:
        raise ValueError(f"home {home_id} nao esta entre os sistemas")

    excluded = 0
    if mode == MODE_PROXIMIDADE:
        cutoff = max_jumps + max(padding, 0)
        visible: list[LayoutNode] = []
        for node in systems.values():
            distance = node.distance
            if distance is None:
                # sem rota por gates: fora do recorte de proximidade
                if not node.is_home:
                    excluded += 1
                    continue
            elif not node.is_home and distance > cutoff:
                continue
            visible.append(node)
    else:  # MODE_REGIAO
        home_region = systems[home_id].region_id
        visible = [n for n in systems.values() if n.region_id == home_region]

    visible_ids = {node.system_id for node in visible}
    edges = tuple(
        LayoutEdge(a, b)
        for a, b in gates
        if a in visible_ids and b in visible_ids and a != b
    )

    return MapLayout(
        nodes=tuple(sorted(visible, key=lambda n: n.name)),
        edges=edges,
        home_id=home_id,
        mode=mode,
        bounds=_bounds_of(visible),
        excluded_unreachable=excluded,
    )


def _bounds_of(nodes: list[LayoutNode]) -> Bounds:
    if not nodes:
        return Bounds(0.0, 0.0, 0.0, 0.0)

    xs = [n.x for n in nodes]
    ys = [n.y for n in nodes]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    # região de um único sistema (ou eixo degenerado): span mínimo para o
    # fitInView não colapsar; layouts maiores usam as coordenadas reais
    if max_x - min_x < 1e-6:
        min_x, max_x = min_x - DEFAULT_SPAN / 2, max_x + DEFAULT_SPAN / 2
    if max_y - min_y < 1e-6:
        min_y, max_y = min_y - DEFAULT_SPAN / 2, max_y + DEFAULT_SPAN / 2

    return Bounds(min_x, min_y, max_x, max_y)

# ---------------------------------------------------------------------- #
# Projeção de exibição                                                    #
# ---------------------------------------------------------------------- #

DISPLAY_SPAN = 1000.0  # maior lado do mapa projetado (unidades de cena)


def project_display(layout: MapLayout, span: float = DISPLAY_SPAN) -> MapLayout:
    """Projeta o layout para um espaço de exibição de tamanho fixo.

    O SDE traz coordenadas em **escala arbitrária** (proposta): com raio de nó
    fixo em unidades de cena, mapas reais mostrariam pontos invisíveis e dados
    de teste (1 unidade de distância) sobreporiam os nós. A projeção é uniforme
    (mesma escala em x/y), translada para a origem e preserva topologia, ordem
    e distâncias relativas; zoom/pan operam sobre o projetado.
    """
    bounds = layout.bounds
    width, height = bounds.width, bounds.height
    if width <= 0 and height <= 0:
        # nada a escalar (um único nó já tem span mínimo do _bounds_of)
        return layout

    scale = span / max(width, height)
    offset_x, offset_y = bounds.min_x, bounds.min_y

    nodes = tuple(
        LayoutNode(
            system_id=node.system_id,
            name=node.name,
            region_id=node.region_id,
            x=(node.x - offset_x) * scale,
            y=(node.y - offset_y) * scale,
            security=node.security,
            distance=node.distance,
            is_home=node.is_home,
            region_name=node.region_name,
        )
        for node in layout.nodes
    )
    projected = Bounds(
        0.0,
        0.0,
        max(width * scale, 1e-6),
        max(height * scale, 1e-6),
    )
    return MapLayout(
        nodes=nodes,
        edges=layout.edges,
        home_id=layout.home_id,
        mode=layout.mode,
        bounds=projected,
        excluded_unreachable=layout.excluded_unreachable,
    )
