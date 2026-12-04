"""Modelos do pipeline de intel (fase 2B).

Especificação, seção 3, passos 2 e 3:

- **Identificar**: `ChatMessage` (linha do cliente parseada) → texto
  normalizado (somente diferenças de representação; números, `?` e direção
  preservados) → `IntelEvent.dedup_key` (canal, autor, horário EVE e texto
  normalizado).
- **Interpretar**: `DraftMention` (trecho + token + classe, antes de resolver)
  → `ResolvedMention` (token resolvido, ambíguo ou não resolvido).

Sem dependência de banco ou Qt: tudo aqui são dataclasses puras — o parser e o
classificador são testáveis sem SDE importado.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

# ---------------------------------------------------------------------- #
# Classes de menção (especificação, seção 3, passo 3)                     #
# ---------------------------------------------------------------------- #

SIGHTING = "sighting"    # avistamento: "JZV-F4 +3 neuts"
QUESTION = "question"    # pergunta:    "JZV-F4 clear?"
CLEAR = "clear"          # clear:       "JZV-F4 clr"
DIRECTION = "direction"  # direção:     "JZV-F4 -> I60-9Q"

MENTION_CLASSES = (SIGHTING, QUESTION, CLEAR, DIRECTION)


@dataclass(frozen=True)
class ChatMessage:
    """Linha de chat do cliente: `[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3`."""

    eve_time_raw: str              # como veio no colchete
    eve_time: datetime | None      # parseado (ingênuo; None se irreconhecível)
    author: str
    text: str                      # texto original (sem o prefixo/autor)
    normalized_text: str           # canônico: minúsculas, espaços colapsados,
                                   # setas normalizadas; números e '?' intactos

    @property
    def has_intel_potential(self) -> bool:
        """True se há algo além de espaço (pré-filtro barato)."""
        return bool(self.text.strip())


@dataclass(frozen=True)
class DraftMention:
    """Menção extraída pelo parser/classificador, antes da resolução."""

    snippet: str                   # trecho da linha que motivou a menção
    system_token: str | None       # token como apareceu (None = sem token)
    mention_class: str             # SIGHTING | QUESTION | CLEAR | DIRECTION
    quantity: int | None = None    # "+3" -> 3 (sinal preservado)
    direction_from: str | None = None
    direction_to: str | None = None


@dataclass(frozen=True)
class ResolvedMention:
    """Menção com o token resolvido contra o SDE + vocabulário.

    `ambiguous`/`unresolved` mantêm a evidência consultável e suprimem o som
    (especificação, seção 3: "suprimir o som da menção ambígua").
    """

    snippet: str
    mention_class: str
    system_id: int | None
    system_name: str | None
    quantity: int | None = None
    direction_from_id: int | None = None
    direction_to_id: int | None = None
    ambiguous: bool = False
    unresolved: bool = False
    occurrence_at: str | None = None  # ISO do horário EVE (string do banco)

    @property
    def is_located(self) -> bool:
        """True se a menção aponta para exatamente um sistema conhecido."""
        return self.system_id is not None and not self.ambiguous


@dataclass(frozen=True)
class IntelEvent:
    """Evento lógico de chat (uma linha reportada, vistas por N contas)."""

    channel: str
    author: str
    eve_time_raw: str
    eve_time: datetime | None
    original_text: str
    normalized_text: str
    received_at: datetime
    mentions: tuple[ResolvedMention, ...]

    @property
    def dedup_key(self) -> str:
        """Canal + autor + horário EVE + texto normalizado (especificação)."""
        return f"{self.channel}|{self.author}|{self.eve_time_raw}|{self.normalized_text}"

    @property
    def eve_time_iso(self) -> str | None:
        return self.eve_time.isoformat() if self.eve_time is not None else None


@dataclass(frozen=True)
class ProcessResult:
    """Resultado de processar uma linha (o que foi gravado)."""

    event: IntelEvent
    event_id: int
    new_event: bool                # False = evento já existia (outra conta/arquivo)
    observation_recorded: bool     # False = observação já registrada (releitura)
