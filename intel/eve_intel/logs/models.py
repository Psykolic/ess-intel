"""Modelos dos chatlogs locais do EVE."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path  # noqa: F401  (documentação de tipo)


@dataclass(frozen=True)
class SessionHeader:
    """Cabeçalho de sessão no topo do arquivo (identidade real do canal)."""

    channel_id: str
    channel_name: str
    listener: str
    session_started_raw: str
    started_at: datetime | None = None

    @property
    def session_id(self) -> str:
        """Identificador estável da sessão (ocorrência do cabeçalho)."""
        return f"{self.channel_id}|{self.listener}|{self.session_started_raw}"


@dataclass(frozen=True)
class LogFileMeta:
    """Metadados de um arquivo descoberto (nome + cabeçalho)."""

    path: Path
    channel_id: str
    channel_name: str
    listener: str
    session_started_raw: str
    session_id: str
    started_at: datetime | None
    encoding: str
    size_bytes: int
    name_hint: str = ""

    @property
    def channel(self) -> str:
        """Nome apresentável do canal (cai para o ID)."""
        return self.channel_name or self.channel_id or self.name_hint


@dataclass(frozen=True)
class ChatLine:
    """Uma linha completa lida de um arquivo, com posição em bytes."""

    path: Path
    file_id: int | None
    byte_start: int
    byte_end: int
    text: str
    started_new_session: bool = False
    header: SessionHeader | None = None

    @property
    def is_header_block(self) -> bool:
        return self.header is not None


@dataclass(frozen=True)
class TruncationEvent:
    path: Path
    previous_offset: int
    new_size: int

    @property
    def lost_bytes(self) -> int:
        return max(0, self.previous_offset - self.new_size)
