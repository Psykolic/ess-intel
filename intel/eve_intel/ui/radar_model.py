"""Faixa de radar — modelo sem Qt (o que desenhar e quando aparecer).

A faixa é um overlay compacto que só aparece quando nasce um **alerta** (linha
nova na tabela `alerts`, gravada pelo pipeline de intel). Este módulo:

- lê alertas novos depois de um `alert_id` (`new_blips_since`), com sistema,
  distância, classe e quantidade da menção, autor e texto do relato;
- começa **silencioso**: a janela guarda `last_alert_id` na abertura, então
  alertas antigos nunca acendem a faixa;
- converte distância em posição na trilha de jumps (`track_fraction`), presa
  em 0..máximo — a faixa pode encolher depois que o alerta foi gravado;
- formata idade e rótulos curtos.

Tudo puro: o widget (`radar_strip.py`) só pinta o `RadarFrame`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..intel.models import CLEAR, DIRECTION, QUESTION, SIGHTING

MAX_BLIPS = 8   # alertas simultâneos na faixa; o mais antigo sai primeiro


CLASS_TAGS = {
    SIGHTING: "HOSTIL",
    DIRECTION: "EM ROTA",
    QUESTION: "PERGUNTA",
    CLEAR: "CLEAR",
}


@dataclass(frozen=True)
class RadarBlip:
    """Um alerta na faixa."""

    alert_id: int
    system_id: int
    system_name: str
    distance: int
    mention_class: str
    quantity: int | None
    author: str
    text: str
    channel: str
    emitted_at: datetime

    @property
    def tag(self) -> str:
        return CLASS_TAGS.get(self.mention_class, self.mention_class.upper() or "ALERTA")

    @property
    def headline(self) -> str:
        """`P-UCRP ×3` — nome e, se houver, a quantidade relatada."""
        if self.quantity and self.quantity > 1:
            return f"{self.system_name} ×{self.quantity}"
        return self.system_name

    def age_seconds(self, now: datetime) -> float:
        return max((_aware(now) - _aware(self.emitted_at)).total_seconds(), 0.0)


@dataclass
class RadarFrame:
    """Estado completo de um quadro da faixa (o widget só pinta isto)."""

    home_name: str
    min_jumps: int
    max_jumps: int
    blips: list[RadarBlip] = field(default_factory=list)   # mais novo primeiro

    def add(self, blips: Sequence[RadarBlip]) -> None:
        """Junta alertas novos (sem repetir id), mais novo primeiro, com teto."""
        known = {blip.alert_id for blip in self.blips}
        fresh = [blip for blip in blips if blip.alert_id not in known]
        merged = sorted([*fresh, *self.blips], key=lambda b: b.alert_id, reverse=True)
        self.blips = merged[:MAX_BLIPS]

    def clear(self) -> None:
        self.blips = []

    @property
    def latest(self) -> RadarBlip | None:
        return self.blips[0] if self.blips else None


# ---------------------------------------------------------------------- #
# Banco                                                                   #
# ---------------------------------------------------------------------- #


def last_alert_id(conn: sqlite3.Connection) -> int:
    """Maior `alert_id` (0 = nenhum): ponto de partida silencioso da janela."""
    row = conn.execute("SELECT MAX(alert_id) AS last FROM alerts").fetchone()
    return int(row["last"] or 0) if row is not None else 0


_BLIPS_SQL = """
SELECT a.alert_id, a.system_id, a.distance, a.emitted_at,
       s.name AS system_name,
       e.author, e.original_text, e.channel,
       (SELECT m.class FROM mentions m
         WHERE m.event_id = a.event_id AND m.system_id = a.system_id
         ORDER BY CASE m.class WHEN :sighting THEN 0 WHEN :direction THEN 1
                               WHEN :question THEN 2 ELSE 3 END,
                  m.mention_id
         LIMIT 1) AS mention_class,
       (SELECT MAX(m.quantity) FROM mentions m
         WHERE m.event_id = a.event_id AND m.system_id = a.system_id) AS quantity
FROM alerts a
JOIN systems s ON s.system_id = a.system_id
JOIN chat_events e ON e.event_id = a.event_id
WHERE a.alert_id > :since
ORDER BY a.alert_id DESC
LIMIT :limit
"""


def new_blips_since(
    conn: sqlite3.Connection, since_alert_id: int, *, limit: int = MAX_BLIPS
) -> list[RadarBlip]:
    """Alertas depois de `since_alert_id`, mais novo primeiro (um por alerta).

    Classe e quantidade vêm das menções do mesmo evento e sistema; subconsulta
    por alerta (não JOIN) para que várias menções nunca dupliquem o blip.
    """
    rows = conn.execute(
        _BLIPS_SQL,
        {
            "since": int(since_alert_id),
            "limit": int(limit),
            "sighting": SIGHTING,
            "direction": DIRECTION,
            "question": QUESTION,
        },
    ).fetchall()
    return [_blip(row) for row in rows]


def _blip(row: sqlite3.Row) -> RadarBlip:
    return RadarBlip(
        alert_id=int(row["alert_id"]),
        system_id=int(row["system_id"]),
        system_name=str(row["system_name"]),
        distance=int(row["distance"]),
        mention_class=str(row["mention_class"] or SIGHTING),
        quantity=int(row["quantity"]) if row["quantity"] is not None else None,
        author=str(row["author"] or ""),
        text=str(row["original_text"] or ""),
        channel=str(row["channel"] or ""),
        emitted_at=parse_time(row["emitted_at"]),
    )


# ---------------------------------------------------------------------- #
# Geometria e texto                                                       #
# ---------------------------------------------------------------------- #


def track_fraction(distance: int, max_jumps: int) -> float:
    """Posição na trilha (0 = home, 1 = máximo), presa aos limites."""
    if max_jumps <= 0:
        return 0.0
    return min(max(distance, 0), max_jumps) / max_jumps


def lane_offsets(blips: Sequence[RadarBlip]) -> dict[int, int]:
    """alert_id → faixa vertical (0, 1, 2…) quando há vários na mesma distância.

    O mais novo fica na faixa 0 (rótulo mais visível).
    """
    used: dict[int, int] = {}
    lanes: dict[int, int] = {}
    for blip in blips:   # já vem do mais novo para o mais antigo
        lane = used.get(blip.distance, 0)
        lanes[blip.alert_id] = lane
        used[blip.distance] = lane + 1
    return lanes


def format_age(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 5:
        return "AGORA"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h"


def jumps_label(distance: int) -> str:
    return "HOME" if distance == 0 else f"{distance}J"


def parse_time(raw: object) -> datetime:
    """ISO do banco → datetime com fuso (sem fuso = UTC)."""
    try:
        value = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)
    return _aware(value)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


__all__ = [
    "CLASS_TAGS",
    "MAX_BLIPS",
    "RadarBlip",
    "RadarFrame",
    "format_age",
    "jumps_label",
    "lane_offsets",
    "last_alert_id",
    "new_blips_since",
    "parse_time",
    "track_fraction",
]
