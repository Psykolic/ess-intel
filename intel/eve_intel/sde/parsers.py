"""Parsers dos arquivos do SDE (YAML) e do CSV de segurança.

Tolera variações entre versões do SDE:
- **formato atual da CCP** (conferido no build 3772124, 2026-12-02): cada arquivo
  é um dicionário indexado pelo ID (`30000001: {name: {en: Tanoo}, ...}`), com
  `position2D` (layout 2D da CCP), `securityStatus` dentro do sistema e
  `destination: {solarSystemID, stargateID}` no stargate;
- formato lista-de-mapas (`- solarSystemID: ...`, usado pelas fixtures);
- campos localizados (`name: {en: Derelik}` ou `name: Derelik`);
- segurança em YAML/CSV separado ou no próprio sistema;
- posição em `position2D`, `position` (x/z, visão de cima) ou x/y soltos.

Funções puras recebendo texto — testáveis sem zip/banco.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from typing import Any

import yaml

from .models import Gate, Region, System

MISSING = "ausente"


class SdeParseError(ValueError):
    """Arquivo do SDE não corresponde ao formato esperado."""


# ---------------------------------------------------------------------- #
# Helpers                                                                #
# ---------------------------------------------------------------------- #


def _text(value: Any) -> str:
    """Extrai texto de campo localizado (`{en: ...}`) ou string pura."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for lang in ("en", "EN", "de", "fr"):
            if lang in value:
                return str(value[lang])
        values = list(value.values())
        return str(values[0]) if values else ""
    return str(value)


def _as_int(value: Any, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise SdeParseError(f"campo '{field}' nao e inteiro: {value!r}") from exc


def _as_float(value: Any, field: str, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise SdeParseError(f"campo '{field}' nao e numero: {value!r}") from exc


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # libyaml: ~10x mais rápido


def _rows(text: str, what: str, id_field: str) -> list[dict[str, Any]]:
    """Linhas do arquivo, aceitando lista de mapas ou dicionário `{id: mapa}`.

    No formato dicionário o ID vem da chave e é copiado para `id_field`.
    """
    data = yaml.load(text, Loader=_LOADER)
    if data is None:
        return []
    if isinstance(data, dict):
        rows = []
        for key, value in data.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault(id_field, key)
                rows.append(row)
        return rows
    if not isinstance(data, list):
        raise SdeParseError(
            f"{what}: esperava lista ou dicionário YAML, obtive {type(data).__name__}"
        )
    return [row for row in data if isinstance(row, dict)]


def _coords(row: dict[str, Any]) -> tuple[float, float, float]:
    """(x, y, z) para o mapa 2D: `position2D` > `position` (x, -z) > x/y soltos."""
    position = row.get("position") if isinstance(row.get("position"), dict) else {}
    flat = row.get("position2D")
    if isinstance(flat, dict):
        return (
            _as_float(flat.get("x"), "position2D.x"),
            _as_float(flat.get("y"), "position2D.y"),
            _as_float(position.get("z"), "position.z"),
        )
    if position:
        x = _as_float(position.get("x"), "position.x")
        z = _as_float(position.get("z"), "position.z")
        return x, -z, z
    return (
        _as_float(row.get("x"), "x"),
        _as_float(row.get("y"), "y"),
        _as_float(row.get("z"), "z", default=0.0),
    )


# ---------------------------------------------------------------------- #
# Regiões                                                                #
# ---------------------------------------------------------------------- #


def parse_regions(text: str) -> list[Region]:
    return [
        Region(region_id=_as_int(row.get("regionID"), "regionID"), name=_text(row.get("name")))
        for row in _rows(text, "regioes", "regionID")
        if row.get("regionID") is not None
    ]


# ---------------------------------------------------------------------- #
# Sistemas                                                               #
# ---------------------------------------------------------------------- #


def parse_systems(text: str) -> list[System]:
    systems: list[System] = []
    for row in _rows(text, "sistemas", "solarSystemID"):
        if row.get("solarSystemID") is None:
            continue
        x, y, z = _coords(row)
        security = row.get("securityStatus", row.get("security"))
        systems.append(
            System(
                system_id=_as_int(row["solarSystemID"], "solarSystemID"),
                name=_text(row.get("solarSystemName") or row.get("name")),
                region_id=_as_int(row.get("regionID"), "regionID"),
                x=x,
                y=y,
                z=z,
                security=_optional_float(security),
            )
        )
    return systems


# ---------------------------------------------------------------------- #
# Distâncias por gates (stargates)                                        #
# ---------------------------------------------------------------------- #


def parse_gates(text: str) -> list[Gate]:
    """Extrai pares de sistemas a partir dos stargates e seus destinos.

    Cada stargate conhece seu `destination` (outro stargate); a ligação real é
    entre os sistemas donos dos dois stargates. Retorna pares canônicos
    (min, max) sem duplicatas; o grafo trata as duas direções.
    """
    stargate_system: dict[int, int] = {}
    raw_pairs: list[tuple[int, int]] = []

    for row in _rows(text, "stargates", "stargateID"):
        if row.get("stargateID") is None or row.get("solarSystemID") is None:
            continue
        stargate_system[_as_int(row["stargateID"], "stargateID")] = _as_int(
            row["solarSystemID"], "solarSystemID"
        )

        destination = row.get("destination")
        if isinstance(destination, dict):  # formato atual: {solarSystemID, stargateID}
            destination = destination.get("stargateID")
        if destination is None:
            continue
        raw_pairs.append(
            (
                _as_int(row["stargateID"], "stargateID"),
                _as_int(destination, "destination"),
            )
        )

    gates: list[Gate] = []
    seen: set[tuple[int, int]] = set()
    for stargate_id, destination_id in raw_pairs:
        from_system = stargate_system.get(stargate_id)
        to_system = stargate_system.get(destination_id)
        if from_system is None or to_system is None or from_system == to_system:
            continue
        pair = (min(from_system, to_system), max(from_system, to_system))
        if pair in seen:
            continue
        seen.add(pair)
        gates.append(Gate(from_system=pair[0], to_system=pair[1]))
    gates.sort(key=lambda g: g.canonical)
    return gates


# ---------------------------------------------------------------------- #
# Segurança por sistema                                                  #
# ---------------------------------------------------------------------- #


def parse_security_yaml(text: str) -> dict[int, float | None]:
    result: dict[int, float | None] = {}
    for row in _rows(text, "seguranca", "solarSystemID"):
        if row.get("solarSystemID") is None:
            continue
        system_id = _as_int(row["solarSystemID"], "solarSystemID")
        result[system_id] = _optional_float(row.get("security"))
    return result


def parse_security_csv(text: str) -> dict[int, float | None]:
    result: dict[int, float | None] = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        raw_id = row.get("solarSystemID") or row.get("solarSystemID ".strip())
        if not raw_id:
            continue
        try:
            system_id = int(raw_id)
        except ValueError:
            continue
        result[system_id] = _optional_float(row.get("security"))
    return result


def parse_security(text: str, is_csv: bool) -> dict[int, float | None]:
    return parse_security_csv(text) if is_csv else parse_security_yaml(text)


def apply_security(systems: Iterable[System], security: dict[int, float | None]) -> list[System]:
    """Acopla `security` aos sistemas (imutáveis → recria)."""
    security = security or {}
    return [  # segurança do arquivo próprio manda; senão a do próprio sistema
        System(
            system_id=s.system_id,
            name=s.name,
            region_id=s.region_id,
            x=s.x,
            y=s.y,
            z=s.z,
            security=security.get(s.system_id, s.security),
        )
        for s in systems
    ]
