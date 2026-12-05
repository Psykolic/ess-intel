"""Modelos do feed zKillboard (R2Z2) e parsing defensivo dos pacotes.

Especificação, seção 2 (fonte zKillboard) e seção 4 (modelo "Kill e cursor").

- `Killmail` guarda o que a fonte dá: killmail_id único, sistema (id do SDE),
  nave, vítima, atacantes disponíveis, **hora do combate**, publicação
  observada quando disponível e recebimento local;
- o parser é tolerante: campo ausente vira `None` em vez de erro — kill com
  `solar_system_id` ausente não é localizável e é descartada pelo escopo
  (mas o cursor global continua avançando, spec seção 4);
- nada de Qt nem rede aqui: parsing puro, testável offline.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Attacker:
    """Atacante disponível no pacote (campos que a fonte informar)."""

    character_id: int | None = None
    corporation_id: int | None = None
    alliance_id: int | None = None
    ship_type_id: int | None = None
    damage_done: int | None = None
    final_blow: bool = False


@dataclass(frozen=True)
class Victim:
    """Vítima da killmail (ESI-shaped)."""

    character_id: int | None = None
    corporation_id: int | None = None
    alliance_id: int | None = None
    ship_type_id: int | None = None
    damage_taken: int | None = None


@dataclass(frozen=True)
class Killmail:
    """Uma kill do pacote R2Z2, normalizada para o banco."""

    killmail_id: int
    solar_system_id: int | None
    combat_at: str
    victim: Victim = field(default_factory=Victim)
    attackers: tuple[Attacker, ...] = ()
    zkill_url: str | None = None
    published_at: str | None = None

    @property
    def is_located(self) -> bool:
        """True se a kill aponta para um sistema conhecido (id do SDE)."""
        return self.solar_system_id is not None

    @property
    def final_blow(self) -> Attacker | None:
        for attacker in self.attackers:
            if attacker.final_blow:
                return attacker
        return None


class KillmailParseError(ValueError):
    """Item do pacote não corresponde ao formato mínimo de killmail."""


def parse_killmail(payload: Mapping[str, Any]) -> Killmail:
    """Item de pacote → `Killmail`.

    Aceita o formato R2Z2 (`killmail` + `zkb`) e, por tolerância, uma killmail
    ESI direta no topo. Levanta `KillmailParseError` quando não é reconhecível.
    """
    if not isinstance(payload, Mapping):
        raise KillmailParseError("item do pacote não é um mapa")

    killmail = payload.get("killmail")
    if not isinstance(killmail, Mapping):
        killmail = payload  # fallback: ESI direto

    killmail_id = _first_int(payload.get("killmail_id"), killmail.get("killmail_id"))
    if killmail_id is None:
        raise KillmailParseError("item sem killmail_id")

    combat_at = _first_str(killmail.get("killmail_time"), payload.get("killmail_time"))
    if not combat_at:
        raise KillmailParseError(f"kill {killmail_id} sem killmail_time")

    zkb = payload.get("zkb") if isinstance(payload.get("zkb"), Mapping) else {}
    zkill_url = _first_str(zkb.get("href"), payload.get("url"))

    published_at = _first_str(
        payload.get("pubDate"),
        payload.get("inserted"),
        zkb.get("inserted"),
    )

    return Killmail(
        killmail_id=killmail_id,
        solar_system_id=_first_int(killmail.get("solar_system_id")),
        combat_at=combat_at,
        victim=_parse_victim(killmail.get("victim")),
        attackers=_parse_attackers(killmail.get("attackers")),
        zkill_url=zkill_url,
        published_at=published_at,
    )


def parse_package(payload: Any) -> list[Killmail]:
    """Pacote (lista de itens) → kills parseadas; itens ruins são ignorados."""
    if not isinstance(payload, Sequence) or isinstance(payload, (str, bytes)):
        raise KillmailParseError("pacote não é uma lista")
    kills: list[Killmail] = []
    for item in payload:
        if not isinstance(item, Mapping):
            continue
        try:
            kills.append(parse_killmail(item))
        except KillmailParseError:
            continue
    return kills


# ---------------------------------------------------------------------- #
# Curto-circuito de parsing                                               #
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class ZKillCursor:
    """Cursor global do R2Z2 (uma linha; id = 1)."""

    sequence: int
    last_success: str | None = None
    last_attempt: str | None = None
    gap_detected: bool = False


def cursor_from_row(row: Mapping[str, Any] | None) -> ZKillCursor | None:
    if row is None:
        return None
    return ZKillCursor(
        sequence=int(row["sequence"]),
        last_success=row["last_success"],
        last_attempt=row["last_attempt"],
        gap_detected=bool(row["gap_detected"]),
    )


# ---------------------------------------------------------------------- #
# Utilidades                                                             #
# ---------------------------------------------------------------------- #


def _first_int(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _first_str(*values: Any) -> str | None:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _parse_victim(raw: Any) -> Victim:
    if not isinstance(raw, Mapping):
        return Victim()
    return Victim(
        character_id=_first_int(raw.get("character_id")),
        corporation_id=_first_int(raw.get("corporation_id")),
        alliance_id=_first_int(raw.get("alliance_id")),
        ship_type_id=_first_int(raw.get("ship_type_id")),
        damage_taken=_first_int(raw.get("damage_taken")),
    )


def _parse_attackers(raw: Any) -> tuple[Attacker, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return ()
    attackers: list[Attacker] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        attackers.append(
            Attacker(
                character_id=_first_int(item.get("character_id")),
                corporation_id=_first_int(item.get("corporation_id")),
                alliance_id=_first_int(item.get("alliance_id")),
                ship_type_id=_first_int(item.get("ship_type_id")),
                damage_done=_first_int(item.get("damage_done")),
                final_blow=bool(item.get("final_blow")),
            )
        )
    return tuple(attackers)


__all__ = [
    "Attacker",
    "Killmail",
    "KillmailParseError",
    "Victim",
    "ZKillCursor",
    "cursor_from_row",
    "parse_killmail",
    "parse_package",
]
