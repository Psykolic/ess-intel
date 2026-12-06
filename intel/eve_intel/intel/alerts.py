"""Planejamento de alertas sonoros (especificação, seção 3, passos 4 e 5).

Regras:

- **elegíveis**: avistamento e direção com sistema resolvido (sem ambiguidade),
  com rota por gates e dentro da faixa `mínimo ≤ distância ≤ máximo`
  (inclusive; home = 0). Pergunta e clear não alertam;
- **um som por evento**: mesmo com vários sistemas citados, quem toca escolhe o
  elegível **mais próximo** (`choose_sound`) — a unicidade no banco
  (`alerts: UNIQUE(event_id, system_id)`) nunca é exercitada porque gravamos um;
- **retomada silenciosa**: o alerta só nasce com o evento novo; releitura ou
  outra conta do mesmo report não cria alerta (nada de alarme repetido).

O som em si toca **depois do commit** (`audio/`); este módulo é puro — teste
sem banco, sem Qt e sem som.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..config import Preferences
from ..logs.discover import eve_clock_now
from .models import CLEAR, DIRECTION, QUESTION, SIGHTING, ResolvedMention

# classes que representam presença reportada (elegíveis ao som)
SOUND_ELIGIBLE_CLASSES = (SIGHTING, DIRECTION)

CLASS_LABELS = {
    SIGHTING: "avistamento",
    QUESTION: "pergunta",
    CLEAR: "clear",
    DIRECTION: "direção",
}


@dataclass(frozen=True)
class AlertPolicy:
    """Faixa sonora, home, expiração e arquivo de som (vem das preferências)."""

    home_system: str
    min_jumps: int
    max_jumps: int
    expiry_minutes: int
    sound_file: str | None = None

    @classmethod
    def from_prefs(cls, prefs: Preferences) -> AlertPolicy:
        return cls(
            home_system=prefs.home_system,
            min_jumps=prefs.min_jumps,
            max_jumps=prefs.max_jumps,
            expiry_minutes=prefs.expiry_minutes,
            sound_file=prefs.sound_file,
        )


@dataclass(frozen=True)
class AlertPlan:
    """Um sistema elegível ao som dentro de um evento."""

    system_id: int
    system_name: str
    distance: int
    mention_class: str
    reason: str


@dataclass(frozen=True)
class AlertRecord:
    """Linha da tabela `alerts` (evento, sistema, distância, motivo, emissão)."""

    event_id: int
    system_id: int
    distance: int
    reason: str
    emitted_at: datetime


def plan_alerts(
    mentions: Iterable[ResolvedMention],
    distances: Mapping[int, int | None],
    policy: AlertPolicy,
    *,
    now: datetime | None = None,
) -> list[AlertPlan]:
    """Sistemas citados que merecem som, ordenados por distância (empate: nome)."""
    reference = (now or eve_clock_now()).replace(tzinfo=None)
    plans: list[AlertPlan] = []

    for mention in mentions:
        if mention.mention_class not in SOUND_ELIGIBLE_CLASSES:
            continue
        if mention.system_id is None or mention.ambiguous:
            continue
        distance = distances.get(mention.system_id)
        if distance is None:
            continue  # sem rota por gates: evidência, sem som
        if not (policy.min_jumps <= distance <= policy.max_jumps):
            continue
        if _is_expired(mention.occurrence_at, reference, policy.expiry_minutes):
            continue  # report vencido: histórico e mapa, sem som

        label = CLASS_LABELS.get(mention.mention_class, mention.mention_class)
        reason = (
            f"{label} em {mention.system_name} a {distance} "
            f"jump{'s' if distance != 1 else ''} do home {policy.home_system}"
        )
        plans.append(
            AlertPlan(
                system_id=mention.system_id,
                system_name=mention.system_name or "",
                distance=distance,
                mention_class=mention.mention_class,
                reason=reason,
            )
        )

    plans.sort(key=lambda plan: (plan.distance, plan.system_name.casefold()))
    return plans


def choose_sound(plans: Iterable[AlertPlan]) -> AlertPlan | None:
    """O som do evento: o plano mais próximo (None = evento sem som)."""
    ordered = sorted(plans, key=lambda plan: (plan.distance, plan.system_name.casefold()))
    return ordered[0] if ordered else None


def _is_expired(occurrence_at: str | None, now_naive: datetime, expiry_minutes: int) -> bool:
    """True se o horário da ocorrência já passou da idade máxima.

    Comparação em hora do cliente (EVE ingênua): `now` é reduzido a naive.
    Ocorrência no futuro (relógio adiantado) conta como recente.
    """
    if not occurrence_at:
        return False
    try:
        occurred = datetime.fromisoformat(occurrence_at).replace(tzinfo=None)
    except ValueError:
        return False
    return (now_naive - occurred) > timedelta(minutes=expiry_minutes)


__all__ = [
    "CLASS_LABELS",
    "SOUND_ELIGIBLE_CLASSES",
    "AlertPlan",
    "AlertPolicy",
    "AlertRecord",
    "choose_sound",
    "plan_alerts",
]
