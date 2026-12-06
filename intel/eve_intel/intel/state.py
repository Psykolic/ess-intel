"""Estado de presença por sistema (especificação, seção 3, regras operacionais).

Regras que este módulo materializa:

- **"JZV-F4 clear?" seguido de "JZV-F4 clr"**: a pergunta mantém o estado; o
  clear encerra o destaque dos avistamentos anteriores daquele sistema e
  **mantém horário e autor acessíveis** (nada é apagado);
- **"Relato expira"**: avistamento mais velho que a idade máxima deixa de
  contar como intel recente (continua no histórico e no mapa regional);
- **fora de ordem**: manda o horário da ocorrência, não o de recebimento.

Funções puras sobre linhas de `mentions` (ou `ResolvedMention`) — para o
banco há `system_states_from_db` abaixo, e a GUI (2D) apenas exibe o resultado.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from ..logs.discover import eve_clock_now
from .models import CLEAR, DIRECTION, SIGHTING


@dataclass(frozen=True)
class SystemIntelState:
    """Estado atual de um sistema segundo os reports do canal."""

    system_id: int
    last_sighting_at: datetime | None   # último avistamento/direção
    cleared_at: datetime | None         # último clear (depois do avistamento)
    active: bool                        # avistamento vigente (não limpo, não expirado)

    @property
    def is_cleared(self) -> bool:
        return self.cleared_at is not None and not self.active


def _to_datetime(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _naive(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=None) if moment is not None else None


def system_states(
    mentions: Iterable[Mapping[str, object]],
    *,
    expiry_minutes: int = 30,
    now: datetime | None = None,
) -> dict[int, SystemIntelState]:
    """Estado por sistema a partir das menções (ordenadas ou não).

    Cada menção precisa de `system_id`, `class` e `occurrence_at` (ou
    `occurrence_at` já como datetime). Perguntas não alteram estado.
    """
    reference = _naive(now or eve_clock_now())

    sightings: dict[int, datetime] = {}
    clears: dict[int, datetime] = {}
    for mention in mentions:
        system_id = mention.get("system_id")
        if system_id is None:
            continue
        occurred = _to_datetime(mention.get("occurrence_at"))
        if occurred is None:
            continue
        klass = str(mention.get("class") or mention.get("mention_class") or "")
        if klass in (SIGHTING, DIRECTION):
            current = sightings.get(system_id)
            if current is None or occurred > current:
                sightings[system_id] = occurred
        elif klass == CLEAR:
            current = clears.get(system_id)
            if current is None or occurred > current:
                clears[system_id] = occurred

    states: dict[int, SystemIntelState] = {}
    for system_id in set(sightings) | set(clears):
        last_sighting = sightings.get(system_id)
        cleared = clears.get(system_id)
        active = _is_active(last_sighting, cleared, expiry_minutes, reference)
        states[system_id] = SystemIntelState(
            system_id=system_id,
            last_sighting_at=last_sighting,
            cleared_at=cleared,
            active=active,
        )
    return states


def _is_active(
    last_sighting: datetime | None,
    cleared: datetime | None,
    expiry_minutes: int,
    reference: datetime | None,
) -> bool:
    """Vigente = avistamento existe, não foi limpo depois e não expirou."""
    if last_sighting is None:
        return False
    if cleared is not None and cleared >= last_sighting:
        return False
    if reference is None or expiry_minutes <= 0:
        return True
    from datetime import timedelta

    age = reference - _naive(last_sighting)
    return age <= timedelta(minutes=expiry_minutes)


def system_states_from_db(
    conn: sqlite3.Connection,
    *,
    expiry_minutes: int = 30,
    now: datetime | None = None,
    since: str | None = None,
) -> dict[int, SystemIntelState]:
    """Estado por sistema direto do banco (para a fila/feed da GUI)."""
    query = (
        "SELECT system_id, class, occurrence_at FROM mentions "
        "WHERE system_id IS NOT NULL"
    )
    params: list[object] = []
    if since:
        query += " AND occurrence_at >= ?"
        params.append(since)
    rows = conn.execute(query, params).fetchall()
    mentions = [dict(row) for row in rows]
    return system_states(mentions, expiry_minutes=expiry_minutes, now=now)


__all__ = [
    "SystemIntelState",
    "system_states",
    "system_states_from_db",
]
