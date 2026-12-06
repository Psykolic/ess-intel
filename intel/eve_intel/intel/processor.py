"""Processador de intel: identify → interpret → persist (fase 2B).

Cola as peças sobre as linhas do `ChatlogWatcher` (fase 2A):

1. **Identify** — `parse_chat_line` + texto normalizado + chave de dedup
   (canal, autor, horário EVE, texto normalizado);
2. **Interpret** — tokens extraídos pelo parser, resolvidos contra o SDE
   importado + vocabulário (`SystemResolver`); 2+ candidatos = ambíguo
   (evidência mantida, som suprimido); sem candidato = token não resolvido
   (registrado para revisão do vocabulário, sem evento);
3. **Persist** — `record_event` grava evento/observações/menções/offset em
   **uma transação**; falha do consumidor deixa o offset para trás e a linha é
   relida (garantia do watcher).

Sem som nem mapa aqui: alertas e `scene.pulse()` chegam na fase 2C.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from ..db.repositories.alerts import record_alert
from ..db.repositories.events import record_event
from ..db.repositories.logfiles import get_log_file
from ..db.repositories.systems import find_system, load_distances
from ..logs.models import ChatLine
from ..utils.logging import get_logger
from .alerts import (
    SOUND_ELIGIBLE_CLASSES,
    AlertPlan,
    AlertPolicy,
    choose_sound,
    plan_alerts,
)
from .models import (
    DIRECTION,
    DraftMention,
    IntelEvent,
    ProcessResult,
    ResolvedMention,
)
from .parser import extract_draft_mentions, parse_chat_line
from .vocabulary import SystemResolver, Vocabulary

log = get_logger("intel.processor")


@dataclass
class ProcessingStats:
    """Contadores honestos de uma rodada (base para o log de revisão)."""

    lines_seen: int = 0
    messages: int = 0
    noise: int = 0
    other_channel: int = 0      # linha de canal não escolhido (filtro das prefs)
    events_new: int = 0
    events_duplicate: int = 0
    observations: int = 0
    mentions: int = 0
    ambiguous_mentions: int = 0
    sde_missing: int = 0
    alerts_recorded: int = 0
    sounds_played: int = 0
    unresolved_tokens: list[str] = field(default_factory=list)

    def note_unresolved(self, token: str) -> None:
        if token not in self.unresolved_tokens:
            self.unresolved_tokens.append(token)

    def as_dict(self) -> dict[str, object]:
        data = dict(self.__dict__)
        data["unresolved_tokens"] = list(self.unresolved_tokens)
        return data


class IntelProcessor:
    """Consumidor de linhas de chat: eventos, observações e menções no banco."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        vocabulary: Vocabulary | None = None,
        resolver: SystemResolver | None = None,
        channels: Iterable[str] | None = None,
        now: Callable[[], datetime] | None = None,
        persist: bool = True,
        policy: AlertPolicy | None = None,
        player=None,
        on_alert: Callable[[int, AlertPlan], None] | None = None,
        on_pulse: Callable[[int], None] | None = None,
    ):
        self.conn = conn
        self.vocabulary = vocabulary or Vocabulary.defaults()
        self.resolver = resolver if resolver is not None else SystemResolver.from_connection(
            conn, self.vocabulary
        )
        self.channels = set(channels) if channels is not None else None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.persist = persist
        self.policy = policy
        self.player = player
        self.on_alert = on_alert
        self.on_pulse = on_pulse
        self.stats = ProcessingStats()
        self._warned_no_sde = False
        self._distances_cache: tuple[int | None, dict[int, int | None]] | None = None

    # ------------------------------------------------------------------ #
    # Linha -> evento                                                    #
    # ------------------------------------------------------------------ #

    def analyze_line(
        self, line: ChatLine, channel: str | None = None
    ) -> IntelEvent | None:
        """Identify + interpret sem tocar o banco (dry-run e testes)."""
        self.stats.lines_seen += 1

        message = parse_chat_line(line.text)
        resolved_channel = channel if channel is not None else self._channel_of(line)
        if self.channels is not None and resolved_channel not in self.channels:
            if message is not None:   # conta mensagens, não cabeçalho/ruído
                self.stats.other_channel += 1
            return None

        if message is None:
            self.stats.noise += 1
            return None
        self.stats.messages += 1

        if not self.resolver.is_ready:
            self.stats.sde_missing += 1
            if not self._warned_no_sde:
                log.warning(
                    "SDE não importado: linhas de intel não serão interpretadas "
                    "(importe o SDE antes de processar chatlogs)"
                )
                self._warned_no_sde = True
            return None

        drafts = extract_draft_mentions(message, self.vocabulary)
        occurrence_at = message.eve_time.isoformat() if message.eve_time else None
        mentions = _merge_mentions(
            resolved
            for resolved in (
                self._resolve_draft(draft, occurrence_at) for draft in drafts
            )
            if resolved is not None
        )
        if not mentions:
            self.stats.noise += 1
            return None

        self.stats.mentions += len(mentions)
        self.stats.ambiguous_mentions += sum(1 for m in mentions if m.ambiguous)

        return IntelEvent(
            channel=resolved_channel,
            author=message.author,
            eve_time_raw=message.eve_time_raw,
            eve_time=message.eve_time,
            original_text=message.text,
            normalized_text=message.normalized_text,
            received_at=self._now(),
            mentions=mentions,
        )

    def process_line(
        self, line: ChatLine, channel: str | None = None
    ) -> ProcessResult | None:
        """Processa uma linha; devolve None quando não gera evento.

        Com `persist=False` (dry-run) apenas analisa. Falha de banco levanta
        exceção — o watcher então não avança o offset e a linha é relida.
        """
        event = self.analyze_line(line, channel)
        if event is None:
            return None
        if not self.persist:
            return None

        event_id, new_event, observation_recorded = record_event(
            self.conn,
            event,
            file_id=line.file_id,
            line_pos=line.byte_start,
            advance_offset_to=line.byte_end,
        )

        if new_event:
            self.stats.events_new += 1
        else:
            self.stats.events_duplicate += 1
        if observation_recorded:
            self.stats.observations += 1

        if new_event and self.policy is not None:
            self._handle_alert(event_id, event)

        return ProcessResult(
            event=event,
            event_id=event_id,
            new_event=new_event,
            observation_recorded=observation_recorded,
        )

    # ------------------------------------------------------------------ #
    # Alerta e som (uma vez por evento, depois do commit)                 #
    # ------------------------------------------------------------------ #

    def _handle_alert(self, event_id: int, event: IntelEvent) -> None:
        """Planeia, grava e toca o som; pula o mapa por `on_pulse`.

        Som só para evento novo (sete contas = um som); o alerta nasce no banco
        antes de tocar, e tocar de novo nunca acontece — a linha só seria
        relida se o commit falhasse, e aí o evento também não existiria.
        """
        if self.policy is None:
            return

        plans = plan_alerts(
            event.mentions, self._distances(), self.policy, now=self._now()
        )
        chosen = choose_sound(plans)
        if chosen is not None:
            alert_id = record_alert(self.conn, event_id, chosen)
            if alert_id is not None:
                self.stats.alerts_recorded += 1
                if self.on_alert is not None:
                    self.on_alert(event_id, chosen)
                self._play()

        for mention in event.mentions:
            if (
                mention.system_id is not None
                and not mention.ambiguous
                and mention.mention_class in SOUND_ELIGIBLE_CLASSES
                and self.on_pulse is not None
            ):
                self.on_pulse(mention.system_id)

    def _play(self) -> None:
        """Toca o som após o commit; falha aqui não interrompe o pipeline."""
        if self.player is None:
            return
        try:
            self.player.play(self.policy.sound_file if self.policy else None)
        except Exception:
            log.exception("falha ao tocar o som de alerta (seguindo sem som)")
            return
        self.stats.sounds_played += 1

    def _distances(self) -> dict[int, int | None]:
        """Distâncias do home (cache por home; recarrega se o home mudar)."""
        if self.policy is None:
            return {}
        home = find_system(self.conn, self.policy.home_system)
        home_id = home.system_id if home is not None else None
        if self._distances_cache is not None and self._distances_cache[0] == home_id:
            return self._distances_cache[1]
        distances = load_distances(self.conn, home_id) if home_id is not None else {}
        self._distances_cache = (home_id, distances)
        return distances

    def refresh_resolver(self) -> None:
        """Reconstrói o resolvedor (após importar SDE ou trocar o vocabulário)."""
        self.resolver = SystemResolver.from_connection(self.conn, self.vocabulary)

    # ------------------------------------------------------------------ #
    # Interno                                                            #
    # ------------------------------------------------------------------ #

    def _channel_of(self, line: ChatLine) -> str:
        row = get_log_file(self.conn, line.path)
        return row["channel"] if row is not None else ""

    def _resolve_draft(
        self, draft: DraftMention, occurrence_at: str | None
    ) -> ResolvedMention | None:
        """Token → menção resolvida; None = não resolvido (sem evento)."""
        if draft.system_token is None:
            return None

        resolution = self.resolver.resolve(draft.system_token)

        direction_from_id: int | None = None
        direction_to_id: int | None = None
        if draft.mention_class == DIRECTION and draft.direction_to:
            destination = self.resolver.resolve(draft.direction_to)
            if destination.unresolved:
                self.stats.note_unresolved(draft.direction_to)
                return None
            if destination.ambiguous:
                resolution = destination  # destino ambíguo → menção ambígua
            else:
                direction_to_id = destination.system_id

        if resolution.unresolved:
            self.stats.note_unresolved(draft.system_token)
            return None

        if not resolution.ambiguous:
            direction_from_id = (
                resolution.system_id if draft.direction_from else None
            )

        return ResolvedMention(
            snippet=draft.snippet,
            mention_class=draft.mention_class,
            system_id=None if resolution.ambiguous else resolution.system_id,
            system_name=None if resolution.ambiguous else resolution.system_name,
            quantity=draft.quantity,
            direction_from_id=direction_from_id,
            direction_to_id=direction_to_id,
            ambiguous=resolution.ambiguous,
            unresolved=False,
            occurrence_at=occurrence_at,
        )


def _merge_mentions(
    mentions: Iterable[ResolvedMention],
) -> tuple[ResolvedMention, ...]:
    """Junta menções do mesmo sistema e classe antes de montar o evento.

    Um nome e o prefixo do mesmo sistema (`AB-CDE AB-C`) resolvem para o
    mesmo `system_id` e geravam duas linhas iguais em `mentions`, estourando
    o `UNIQUE(event_id, system_id, class, occurrence_at)` e travando o canal.
    Fica a primeira menção; quantidade/direção ausentes vêm da repetida.
    """
    merged: list[ResolvedMention] = []
    index: dict[tuple[int, str], int] = {}
    for mention in mentions:
        if mention.system_id is None:
            merged.append(mention)
            continue
        key = (mention.system_id, mention.mention_class)
        position = index.get(key)
        if position is None:
            index[key] = len(merged)
            merged.append(mention)
            continue
        first = merged[position]
        merged[position] = replace(
            first,
            quantity=first.quantity if first.quantity is not None else mention.quantity,
            direction_from_id=(
                first.direction_from_id
                if first.direction_from_id is not None
                else mention.direction_from_id
            ),
            direction_to_id=(
                first.direction_to_id
                if first.direction_to_id is not None
                else mention.direction_to_id
            ),
        )
    return tuple(merged)


def process_lines(
    processor: IntelProcessor, lines: Iterable[ChatLine]
) -> list[ProcessResult]:
    """Atalho para processar um lote de linhas em ordem."""
    results: list[ProcessResult] = []
    for line in lines:
        result = processor.process_line(line)
        if result is not None:
            results.append(result)
    return results


__all__ = [
    "IntelProcessor",
    "ProcessingStats",
    "process_lines",
]
