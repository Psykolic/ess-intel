"""Tailer de arquivo de chatlog: leitura incremental byte-exact.

Responsabilidades (especificação, seção 2 — fonte Chatlogs):

- detectar a codificação (BOM UTF-16 LE/BE, UTF-8, fallback);
- expor apenas linhas **completas**; o resto fica em buffer até a quebra de
  linha chegar — o offset só avança em linha completa confirmada;
- detectar truncamento/rotação (arquivo encolheu);
- reconhecer novos cabeçalhos de sessão dentro do arquivo.

Não depende de Qt nem de banco: a orquestração fica no `ChatlogWatcher`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .discover import CHANNEL_ID_LINE, SEPARATOR_LINE, parse_header_block
from .models import ChatLine, SessionHeader, TruncationEvent

BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
)
HEADER_PEEK_BYTES = 4096
_ZERO_RATIO_THRESHOLD = 0.2
HEADER_MAX_LINES = 12


class TailerError(RuntimeError):
    """Falha ao ler o arquivo (permissão, remoção, I/O)."""


@dataclass(frozen=True)
class PollResult:
    """Resultado de uma rodada de leitura de um arquivo."""

    lines: tuple[ChatLine, ...] = ()
    truncation: TruncationEvent | None = None


@dataclass
class TailerStats:
    lines_read: int = 0
    truncations: int = 0
    sessions: int = 0
    decode_failures: int = 0


@dataclass
class LogfileTailer:
    """Leitura incremental de um arquivo, com buffer de linha parcial.

    `start_offset` explícito tem prioridade sobre `start_at_end` (usado na
    primeira execução para não varrer o histórico).
    """

    path: Path
    encoding: str | None = None
    start_at_end: bool = False
    start_offset: int | None = None
    file_id: int | None = None

    # `_confirmed`: byte seguinte ao último fim de linha COMPLETO — é o que
    # persiste (retomar sem reprocessar). `_buffer` guarda a linha parcial, então
    # a posição de leitura é `_confirmed + len(_buffer)`, não `_confirmed`.
    _confirmed: int = field(default=0, init=False)
    _buffer: bytes = field(default=b"", init=False)
    _initialized: bool = field(default=False, init=False)
    _header: SessionHeader | None = field(default=None, init=False)
    _header_block: list[str] | None = field(default=None, init=False)
    _pending_separator: tuple[str, int] | None = field(default=None, init=False)
    _closing_separator_expected: bool = field(default=False, init=False)
    stats: TailerStats = field(default_factory=TailerStats, init=False)

    # ------------------------------------------------------------------ #
    # Propriedades                                                        #
    # ------------------------------------------------------------------ #

    @property
    def offset(self) -> int:
        """Byte seguinte ao último byte de linha completa confirmada."""
        return self._confirmed

    @property
    def partial_bytes(self) -> int:
        return len(self._buffer)

    @property
    def header(self) -> SessionHeader | None:
        return self._header

    @property
    def detected_encoding(self) -> str:
        self.initialize()
        return self.encoding or "utf-16-le"

    def _read_position(self) -> int:
        """Onde a próxima leitura começa (fim do buffer atual)."""
        return self._confirmed + len(self._buffer)

    # ------------------------------------------------------------------ #
    # Inicialização                                                       #
    # ------------------------------------------------------------------ #

    def initialize(self) -> None:
        """Prepara encoding e offset inicial (idempotente)."""
        if self._initialized:
            return

        try:
            raw = _read_prefix(self.path, HEADER_PEEK_BYTES)
            if self.encoding is None:
                self.encoding = detect_encoding(raw)
        except OSError as exc:
            raise TailerError(f"nao foi possivel abrir {self.path}: {exc}") from exc

        if self.start_offset is not None:
            self._confirmed = max(0, self.start_offset)
        elif self.start_at_end:
            self._confirmed = _file_size(self.path)

        self._initialized = True

    # ------------------------------------------------------------------ #
    # Leitura                                                             #
    # ------------------------------------------------------------------ #

    def poll_once(self) -> PollResult:
        """Lê o que há de novo e devolve linhas completas + truncamento."""
        self.initialize()

        size = _file_size(self.path)
        truncation: TruncationEvent | None = None
        lines: list[ChatLine] = []

        if size < self._read_position():
            truncation = TruncationEvent(
                path=self.path, previous_offset=self._confirmed, new_size=size
            )
            self.stats.truncations += 1
            self._confirmed = 0
            self._buffer = b""

        read_from = self._read_position()
        if size > read_from:
            self._buffer += self._read_range(read_from, size)
            lines.extend(self._drain_complete_lines())

        return PollResult(lines=tuple(lines), truncation=truncation)

    # ------------------------------------------------------------------ #

    def _drain_complete_lines(self) -> list[ChatLine]:
        results: list[ChatLine] = []
        newline = self._newline_bytes()

        while True:
            index = self._buffer.find(newline)
            if index < 0:
                break

            raw_line = self._buffer[:index]
            start = self._confirmed
            # consome a sequência de nova linha completa (1 ou 2 bytes)
            self._confirmed += index + len(newline)
            self._buffer = self._buffer[index + len(newline):]

            if raw_line.endswith(b"\r"):
                raw_line = raw_line[:-1]

            line = self._decode(raw_line)
            if line == "" and start == 0:
                # primeira linha vazia (BOM/utf-16): não emite
                continue

            results.extend(self._process_line(line, start))

        return results

    def _process_line(self, line: str, start: int) -> list[ChatLine]:
        """Classifica a linha: chat, bloco de cabeçalho ou separador (descartado).

        Separadores só são descartados quando pertencem a um bloco de cabeçalho —
        por isso o lookahead de uma linha (`_pending_separator`) e o descarte do
        separador de fechamento que segue o cabeçalho.
        """
        if self._header_block is not None:
            return self._continue_header_block(line, start)

        if self._closing_separator_expected:
            self._closing_separator_expected = False
            if _is_separator(line):
                return []

        if self._pending_separator is not None:
            pending_text, pending_start = self._pending_separator
            self._pending_separator = None
            if _looks_like_header_start(line):
                # separador pertencia ao cabeçalho: descartado
                self._header_block = [line]
                return self._maybe_header_result(start)
            # não era cabeçalho: o separador era conteúdo, emite antes
            self.stats.lines_read += 1
            emitted = [
                ChatLine(
                    path=self.path,
                    file_id=self.file_id,
                    byte_start=pending_start,
                    byte_end=start,
                    text=pending_text,
                )
            ]
            return emitted + self._process_line(line, start)

        if _is_separator(line):
            self._pending_separator = (line, start)
            return []

        if _looks_like_header_start(line):
            self._header_block = [line]
            return self._maybe_header_result(start)

        return [self._chat_line(line, start)]

    def _maybe_header_result(self, start: int) -> list[ChatLine]:
        header = self._try_finish_header_block()
        if header is not None:
            return self._finish_header(header, start)
        return []

    def _chat_line(self, line: str, start: int) -> ChatLine:
        self.stats.lines_read += 1
        return ChatLine(
            path=self.path,
            file_id=self.file_id,
            byte_start=start,
            byte_end=self._confirmed,
            text=line,
        )

    # ------------------------------------------------------------------ #
    # Cabeçalho de sessão                                                 #
    # ------------------------------------------------------------------ #

    def _continue_header_block(self, line: str, start: int) -> list[ChatLine]:
        assert self._header_block is not None  # noqa: S101  (invariante interna)
        self._header_block.append(line)
        header = self._try_finish_header_block()
        if header is not None:
            return self._finish_header(header, start)
        if len(self._header_block) >= HEADER_MAX_LINES:
            self._header_block = None  # bloco não fechou: descarta
        return []

    def _try_finish_header_block(self) -> SessionHeader | None:
        """Bloco completo cabeçalho? (parse exige canal, ouvinte e início)."""
        if self._header_block is None:
            return None
        return parse_header_block(list(self._header_block))

    def _finish_header(self, header: SessionHeader, start: int) -> list[ChatLine]:
        block_text = " | ".join(self._header_block or [])
        self._header = header
        self._header_block = None
        self._closing_separator_expected = True
        self.stats.sessions += 1
        return [
            ChatLine(
                path=self.path,
                file_id=self.file_id,
                byte_start=start,
                byte_end=self._confirmed,
                text=block_text,
                started_new_session=True,
                header=header,
            )
        ]

    # ------------------------------------------------------------------ #

    def _decode(self, raw_line: bytes) -> str:
        if raw_line[:2] in (b"\xff\xfe", b"\xfe\xff"):
            raw_line = raw_line[2:]
        try:
            return raw_line.decode(self.encoding or "utf-16-le", errors="replace")
        except (LookupError, UnicodeDecodeError):
            self.stats.decode_failures += 1
            return raw_line.decode("utf-8", errors="replace")

    def _newline_bytes(self) -> bytes:
        """Sequência de fim de linha conforme a codificação do arquivo.

        UTF-16 codifica '\n' em dois bytes (LE: 0A 00 / BE: 00 0A) — procurar
        só por b"\n" deixaria o byte alto da próxima linha solto e desalinharia
        toda a decodificação seguinte.
        """
        encoding = (self.encoding or "").lower()
        if encoding == "utf-16-le":
            return b"\n\x00"
        if encoding == "utf-16-be":
            return b"\x00\n"
        return b"\n"

    def _read_range(self, start: int, end: int) -> bytes:
        with open(self.path, "rb") as handle:
            handle.seek(start)
            return handle.read(end - start)


# ---------------------------------------------------------------------- #
# Funções auxiliares                                                      #
# ---------------------------------------------------------------------- #


def detect_encoding(raw: bytes) -> str:
    """Detecta a codificação pelos primeiros bytes (BOM manda)."""
    for bom, encoding in BOMS:
        if raw.startswith(bom):
            return encoding

    sample = raw[:512]
    if sample and sample.count(0) / len(sample) > _ZERO_RATIO_THRESHOLD:
        return "utf-16-le"  # ASCII alternado com 0x00, sem BOM

    for encoding in ("utf-8", "cp1252"):
        try:
            raw[:512].decode(encoding)
            return encoding
        except UnicodeDecodeError:
            continue
    return "utf-8"


def _looks_like_header_start(line: str) -> bool:
    """Linha de chat (timestamp entre colchetes) nunca inicia cabeçalho."""
    stripped = line.strip()
    if stripped.startswith("["):
        return False
    return CHANNEL_ID_LINE.match(line) is not None


def _is_separator(line: str) -> bool:
    return SEPARATOR_LINE.match(line.strip()) is not None


def _read_prefix(path: Path, max_bytes: int) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(max_bytes)


def _file_size(path: Path) -> int:
    return path.stat().st_size
