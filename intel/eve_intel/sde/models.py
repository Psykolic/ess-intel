"""Modelos do SDE (versão identificada, regiões, sistemas, gates).

Fonte: Static Data Export da CCP (ver referências na documentação).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Region:
    region_id: int
    name: str


@dataclass(frozen=True)
class System:
    """Sistema solar com posição de mapa 3D (projeção 2D = x/y)."""

    system_id: int
    name: str
    region_id: int
    x: float
    y: float
    z: float = 0.0
    security: float | None = None

    @property
    def is_highsec(self) -> bool:
        return self.security is not None and self.security >= 0.45

    @property
    def is_nullsec(self) -> bool:
        return self.security is not None and self.security <= 0.0


@dataclass(frozen=True)
class Gate:
    """Ligação direcionada entre dois sistemas.

    Stargates são bidirecionais; o grafo guarda as duas direções. O importador
    normaliza cada par uma única vez (min, max) ao aplicar no banco.
    """

    from_system: int
    to_system: int

    @property
    def canonical(self) -> tuple[int, int]:
        return (min(self.from_system, self.to_system), max(self.from_system, self.to_system))


@dataclass
class SdeDataset:
    """Conjunto completo importado de uma versão do SDE."""

    build: str
    source: str
    regions: list[Region] = field(default_factory=list)
    systems: list[System] = field(default_factory=list)
    gates: list[Gate] = field(default_factory=list)


@dataclass(frozen=True)
class SdeVersion:
    """Versão aplicada ao banco."""

    build: str
    source: str
    systems: int
    regions: int
    gates: int

    def to_json_dict(self) -> dict[str, object]:
        return {
            "build": self.build,
            "source": self.source,
            "systems": self.systems,
            "regions": self.regions,
            "gates": self.gates,
        }
