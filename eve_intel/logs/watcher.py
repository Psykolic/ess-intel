"""ChatlogWatcher: orquestra descoberta, tailers e offsets persistidos.

Políticas (especificação, seção 3, passo 1):

1. **primeira execução** em um arquivo existente → começa no fim (não varre o
   histórico; quem quiser rever usa o banco depois);
2. **retomada** de arquivo conhecido → parte do último offset confirmado;
3. **arquivo de sessão criado durante a execução** → lido desde o cabeçalho
   (a sessão começou depois do app, então não é histórico).

"Acompanhar apenas arquivos ativos" + "conferir periodicamente o crescimento
dos arquivos mesmo se uma notificação falhar": a rodada é por polling, o que
também cobre arquivos que o observador de filesystem perdeu.

Sem Qt aqui: a thread gráfica só recebe as linhas prontas (integração na fase
2D, junto ao feed).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ..db.repositories.logfiles import (
    deactivate_missing,
    get_log_file,
    mark_offset,
    set_active,
    upsert_log_file,
)
from .discover import describe_file, iter_log_files
from .models import ChatLine, LogFileMeta
from .tailer import LogfileTailer, TailerError

LineHandler = Callable[[ChatLine], None]
TruncationHandler = Callable[[object], None]
ErrorHandler = Callable[[Path, Exception], None]


@dataclass
class WatcherStats:
    files_discovered: int = 0
    files_new: int = 0
    lines_emitted: int = 0
    sessions: int = 0
    truncations: int = 0
    errors: int = 0


@dataclass
class ChatlogWatcher:
    """Observa a pasta de chatlogs e emite linhas novas por callback."""

    folder: Path
    conn: sqlite3.Connection
    app_started_at: datetime
    on_line: LineHandler | None = None
    on_truncation: TruncationHandler | None = None
    on_error: ErrorHandler | None = None
    persist_offsets: bool = True  # False = dry-run: relê a mesma linha depois
    # modo contínuo (janela): só arquivos com escrita recente são seguidos
    active_within: timedelta | None = None
    # False = quem chama decide quando varrer a pasta (refresh); a rodada vazia
    # não relê a pasta inteira a cada segundo
    auto_discover: bool = True
    # True = falha do consumidor fica no arquivo (relido do offset confirmado
    # na próxima rodada) e os demais arquivos seguem; False = propaga (CLI)
    isolate_errors: bool = False
    clock: Callable[[], float] | None = None   # time.time injetável (testes)

    _tailers: dict[Path, LogfileTailer] = field(default_factory=dict, init=False)
    _marked: dict[Path, int] = field(default_factory=dict, init=False)
    _dormant: dict[Path, int] = field(default_factory=dict, init=False)
    stats: WatcherStats = field(default_factory=WatcherStats, init=False)

    # ------------------------------------------------------------------ #
    # Descoberta                                                          #
    # ------------------------------------------------------------------ #

    def discover(self) -> list[LogFileMeta]:
        """Descobre arquivos e decide a política de offset inicial de cada um.

        Com `active_within`, arquivos sem escrita recente não ganham tailer;
        os ainda desconhecidos têm o tamanho lembrado (`_dormant`) para que, se
        voltarem a crescer, a leitura comece dali — sem perder a primeira linha.
        """
        metas: list[LogFileMeta] = []
        present: set[str] = set()

        for path in iter_log_files(self.folder):
            present.add(str(path))
            if not self._is_recent(path):
                if get_log_file(self.conn, path) is None:
                    size = _size_or_none(path)
                    if size is not None:
                        self._dormant[path] = size
                continue
            meta = self._track(path)
            if meta is not None:
                metas.append(meta)

        deactivate_missing(self.conn, present)
        return metas

    def refresh(self) -> int:
        """Nova varredura sem refazer tailers existentes; devolve quantos entraram.

        Arquivo novo (cliente que logou depois) ganha tailer; o que saiu da
        janela de atividade perde o seu (volta do offset confirmado se acordar);
        o que sumiu da pasta é esquecido.
        """
        added = 0
        present: set[str] = set()
        for path in iter_log_files(self.folder):
            present.add(str(path))
            recent = self._is_recent(path)
            if path in self._tailers:
                if not recent:
                    self._drop(path)
                continue
            if not recent:
                continue
            if self._track(path) is not None:
                added += 1

        for path in list(self._tailers):
            if str(path) not in present:
                self._drop(path)
        deactivate_missing(self.conn, present)
        return added

    def _track(self, path: Path) -> LogFileMeta | None:
        existing = get_log_file(self.conn, path)
        try:
            meta = describe_file(path, encoding=_known_encoding(self.conn, path))
        except OSError as exc:
            self._emit_error(path, exc)
            return None

        if existing is None:
            # primeira vez que vemos este arquivo
            # sessão criada durante a execução lê do cabeçalho; histórico começa no fim
            dormant = self._dormant.pop(path, None)
            if dormant is not None:
                offset = min(dormant, meta.size_bytes)   # acordou: lê o que veio depois
            elif _session_started_after(meta, self.app_started_at):
                offset = 0
            else:
                offset = meta.size_bytes
            upsert_log_file(self.conn, meta, offset=offset)
            self.stats.files_new += 1
        else:
            # metadados podem ter mudado (sessão reescrita no arquivo);
            # o offset confirmado nunca regride
            offset = int(existing["offset"])
            upsert_log_file(self.conn, meta, offset=None, active=True)

        file_id = get_log_file(self.conn, path)["file_id"]
        self._tailers[path] = LogfileTailer(
            path=path,
            encoding=meta.encoding,
            start_offset=offset,
            start_at_end=False,
            file_id=file_id,
        )
        self._marked[path] = offset
        self.stats.files_discovered += 1
        return meta

    def _drop(self, path: Path) -> None:
        self._tailers.pop(path, None)
        self._marked.pop(path, None)

    def _is_recent(self, path: Path) -> bool:
        if self.active_within is None:
            return True
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        now = self.clock() if self.clock is not None else datetime.now().timestamp()
        return now - mtime <= self.active_within.total_seconds()

    # ------------------------------------------------------------------ #
    # Rodada                                                              #
    # ------------------------------------------------------------------ #

    def poll_once(self) -> list[ChatLine]:
        """Lê todos os tailers ativos; devolve e entrega as linhas novas."""
        emitted: list[ChatLine] = []

        if not self._tailers and self.auto_discover:
            self.discover()

        for path, tailer in list(self._tailers.items()):
            try:
                result = tailer.poll_once()
            except TailerError as exc:
                self._emit_error(path, exc)
                continue

            if result.truncation is not None:
                self.stats.truncations += 1
                if self.on_truncation is not None:
                    self.on_truncation(result.truncation)

            consumed = True
            for line in result.lines:
                line = _with_file_id(line, tailer.file_id)
                self.stats.lines_emitted += 1
                emitted.append(line)
                if self.on_line is not None:
                    try:
                        self.on_line(line)
                    except Exception as exc:
                        # consumidor falhou: NÃO avança o offset — a linha será
                        # relida (garantia de não perder intel em falha do banco)
                        consumed = False
                        if not self.isolate_errors:
                            raise
                        self._emit_error(path, exc)
                        self._rewind(path, tailer)
                        break

            # offset confirmado só depois de todas as linhas consumidas
            # (dry-run com persist_offsets=False deixa o offset onde estava);
            # sem mudança, sem escrita (rodadas de 1 s com vários arquivos)
            if (
                consumed
                and self.persist_offsets
                and self._marked.get(path) != tailer.offset
            ):
                mark_offset(self.conn, path, tailer.offset)
                self._marked[path] = tailer.offset

        return emitted

    # ------------------------------------------------------------------ #
    # Controle                                                            #
    # ------------------------------------------------------------------ #

    def _rewind(self, path: Path, tailer: LogfileTailer) -> None:
        """Recria o tailer no offset confirmado do banco (relê a linha que falhou)."""
        row = get_log_file(self.conn, path)
        offset = int(row["offset"]) if row is not None else tailer.offset
        self._tailers[path] = LogfileTailer(
            path=path, encoding=tailer.encoding, start_offset=offset,
            start_at_end=False, file_id=tailer.file_id,
        )
        self._marked[path] = offset

    def forget(self, path: Path) -> None:
        self._tailers.pop(Path(path), None)
        set_active(self.conn, path, False)

    def active_paths(self) -> list[Path]:
        return list(self._tailers)

    def tailer_for(self, path: Path) -> LogfileTailer | None:
        return self._tailers.get(Path(path))

    # ------------------------------------------------------------------ #

    def _emit_error(self, path: Path, exc: Exception) -> None:
        self.stats.errors += 1
        if self.on_error is not None:
            self.on_error(path, exc)


# ---------------------------------------------------------------------- #
# Utilidades                                                              #
# ---------------------------------------------------------------------- #


def _known_encoding(conn: sqlite3.Connection, path: Path) -> str | None:
    row = get_log_file(conn, path)
    if row and row["encoding"]:
        return row["encoding"]
    return None


def _size_or_none(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _session_started_after(meta: LogFileMeta, moment: datetime) -> bool:
    """True se a sessão do arquivo começou depois de `moment`."""
    if meta.started_at is None:
        return False
    return meta.started_at > moment


def _with_file_id(line: ChatLine, file_id: int | None) -> ChatLine:
    if line.file_id == file_id:
        return line
    return ChatLine(
        path=line.path,
        file_id=file_id,
        byte_start=line.byte_start,
        byte_end=line.byte_end,
        text=line.text,
        started_new_session=line.started_new_session,
        header=line.header,
    )


def lines_of(files: Iterable[ChatLine]) -> list[str]:
    return [line.text for line in files]
