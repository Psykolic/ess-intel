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
from ..utils.logging import get_logger
from .discover import describe_file, iter_log_files
from .models import ChatLine, LogFileMeta
from .tailer import LogfileTailer, TailerError

log = get_logger("logs.watcher")

# um canal troca de arquivo quando o seguido fica este tanto atrás do mais novo
SWITCH_LAG_S = 15.0
# falhas determinísticas seguidas até pular só aquela linha (não perder o canal)
LINE_SKIP_AFTER_FAILURES = 3
# erros de banco/disco que podem passar: a linha é relida, nunca pulada
TRANSIENT_SQLITE_MARKERS = ("locked", "busy", "disk", "i/o", "readonly")

LineHandler = Callable[[ChatLine], None]
TruncationHandler = Callable[[object], None]
ErrorHandler = Callable[[Path, Exception], None]


@dataclass
class WatcherStats:
    files_discovered: int = 0
    files_new: int = 0
    lines_emitted: int = 0
    lines_skipped: int = 0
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
    # True = um único arquivo por canal (decisão do dono, 05/12/2026): com
    # vários personagens no mesmo canal, lê só o log de um deles. Troca para
    # outro só quando o atual para de ser escrito (fica SWITCH_LAG_S atrás).
    one_per_channel: bool = False
    # canais monitorados (prefs.channels); None = todos. Arquivos de outros
    # canais nem ganham tailer (antes eram lidos e descartados no processador).
    channels: frozenset[str] | None = None

    _tailers: dict[Path, LogfileTailer] = field(default_factory=dict, init=False)
    _marked: dict[Path, int] = field(default_factory=dict, init=False)
    _dormant: dict[Path, int] = field(default_factory=dict, init=False)
    # falhas determinísticas por (arquivo, byte inicial da linha)
    _failures: dict[tuple[Path, int], int] = field(default_factory=dict, init=False)
    _channel_of: dict[Path, str] = field(default_factory=dict, init=False)
    # arquivo seguido → irmãos do mesmo canal (checagem barata de troca por rodada)
    _siblings: dict[Path, list[Path]] = field(default_factory=dict, init=False)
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
        recent: list[Path] = []

        for path in iter_log_files(self.folder):
            present.add(str(path))
            if not self._is_recent(path):
                if get_log_file(self.conn, path) is None:
                    size = _size_or_none(path)
                    if size is not None:
                        self._dormant[path] = size
                continue
            recent.append(path)

        for path in self._select(recent):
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
        recent: list[Path] = []
        for path in iter_log_files(self.folder):
            present.add(str(path))
            if self._is_recent(path):
                recent.append(path)
            elif path in self._tailers:
                self._drop(path)

        selected = self._select(recent)
        for path in list(self._tailers):
            if path in recent and path not in selected:
                self._drop(path)   # outro personagem assumiu o canal
        for path in selected:
            if path in self._tailers:
                continue
            if self._track(path) is not None:
                added += 1

        for path in list(self._tailers):
            if str(path) not in present:
                self._drop(path)
        deactivate_missing(self.conn, present)
        return added

    def _select(self, recent: list[Path]) -> list[Path]:
        """Arquivos a seguir: filtra canais e, com `one_per_channel`, um por canal.

        Por canal, o arquivo já seguido continua enquanto não ficar mais de
        `SWITCH_LAG_S` atrás do mais recente do canal; senão vence o de escrita
        mais recente. Dos preteridos guarda-se o tamanho em `_dormant` só
        enquanto o seguido está ao menos tão atualizado quanto eles (o que veio
        até ali o seguido já leu); numa troca a leitura começa desse ponto e
        as linhas repetidas o dedup descarta — nada se perde.
        """
        if self.channels is not None:
            recent = [p for p in recent if self._channel_key(p) in self.channels]
        if not self.one_per_channel:
            return list(recent)
        groups: dict[str, list[tuple[float, Path]]] = {}
        for path in recent:
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            groups.setdefault(self._channel_key(path), []).append((mtime, path))
        chosen: list[Path] = []
        self._siblings = {}
        for items in groups.values():
            newest_mtime, newest = max(items, key=lambda item: (item[0], item[1].name))
            current = [(m, p) for m, p in items if p in self._tailers]
            pick_mtime, pick = newest_mtime, newest
            if current and newest_mtime - current[0][0] <= SWITCH_LAG_S:
                pick_mtime, pick = current[0]
            chosen.append(pick)
            others = [p for _m, p in items if p != pick]
            self._siblings[pick] = others
            for mtime, path in items:
                if path == pick:
                    continue
                if path not in self._dormant or pick_mtime >= mtime:
                    size = _size_or_none(path)
                    if size is not None:
                        self._dormant[path] = size
        return sorted(chosen, key=lambda p: p.name)

    def _switch_due(self) -> bool:
        """Algum canal tem irmão mais de SWITCH_LAG_S à frente do seguido?"""
        for current, siblings in self._siblings.items():
            if current not in self._tailers or not siblings:
                continue
            try:
                current_mtime = current.stat().st_mtime
            except OSError:
                return True
            for sibling in siblings:
                try:
                    if sibling.stat().st_mtime - current_mtime > SWITCH_LAG_S:
                        return True
                except OSError:
                    continue
        return False

    def _channel_key(self, path: Path) -> str:
        key = self._channel_of.get(path)
        if key is None:
            try:
                key = describe_file(path, encoding=_known_encoding(self.conn, path)).channel
            except OSError:
                key = ""
            self._channel_of[path] = key
        return key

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
            standby = self._dormant.pop(path, None)
            if standby is not None and standby > offset:
                # voltou a ser o arquivo do canal: o trecho entre o offset
                # antigo e `standby` já foi lido pelo log de outro personagem
                offset = min(standby, meta.size_bytes)
                mark_offset(self.conn, path, offset)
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
        elif self.one_per_channel and self._switch_due():
            self.refresh()   # o log seguido parou: assume o de outro personagem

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
                if self.on_line is None:
                    continue
                try:
                    self.on_line(line)
                except Exception as exc:
                    if not self.isolate_errors:
                        raise
                    # linha problemática não pode travar o canal: transitória
                    # é relida para sempre; determinística é pulada após 3
                    # rodadas (offset confirmado depois dela, demais seguem)
                    if not self._handle_line_error(path, tailer, line, exc):
                        consumed = False
                        break
                else:
                    self._failures.pop((path, line.byte_start), None)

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

    def _handle_line_error(
        self, path: Path, tailer: LogfileTailer, line: ChatLine, exc: Exception
    ) -> bool:
        """Decide o destino da linha que falhou; True = segue para a próxima.

        Transitória (disco/banco ocupado): volta ao offset confirmado e tenta
        de novo sempre — intel não se perde. Determinística: conta a falha por
        (arquivo, byte inicial); na terceira rodada pula só essa linha e
        confirma o offset depois dela.
        """
        self._emit_error(path, exc)
        if _is_transient(exc):
            self._rewind(path, tailer)
            return False

        key = (path, line.byte_start)
        failures = self._failures.get(key, 0) + 1
        self._failures[key] = failures
        if failures < LINE_SKIP_AFTER_FAILURES:
            self._rewind(path, tailer)
            return False

        # O pulo só vale depois de o offset gravado confirmar o avanço. Se a
        # gravação falhar (banco ocupado), nada é contado e a contagem fica em
        # LINE_SKIP_AFTER_FAILURES: a próxima rodada tenta pular de novo.
        if not self._skip_line(path, line, exc):
            self._failures[key] = LINE_SKIP_AFTER_FAILURES
            self._rewind(path, tailer)
            return False
        self._failures.pop(key, None)
        return True

    def _skip_line(self, path: Path, line: ChatLine, exc: Exception) -> bool:
        """Confirma o offset do pulo; só então conta e avisa (sem texto de chat).

        Devolve False quando a gravação do offset falha de forma transitória:
        o offset e o contador não avançam e o chamador rebobina o tailer.
        """
        if self.persist_offsets:
            try:
                mark_offset(self.conn, path, line.byte_end)
            except Exception as mark_exc:
                if not _is_transient(mark_exc):
                    raise
                self._emit_error(path, mark_exc)
                return False
            self._marked[path] = line.byte_end
        self.stats.lines_skipped += 1
        log.warning(
            "linha pulada em %s (offset %d): %s; seguindo o canal",
            path.name,
            line.byte_start,
            type(exc).__name__,
        )
        return True

    def forget(self, path: Path) -> None:
        self._tailers.pop(Path(path), None)
        set_active(self.conn, path, False)

    def active_paths(self) -> list[Path]:
        return list(self._tailers)

    def active_channels(self) -> list[str]:
        """Canais seguidos agora (um nome por canal ativo, sem repetição)."""
        names = {self._channel_key(path) for path in self._tailers}
        return sorted(name for name in names if name)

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


def _is_transient(exc: Exception) -> bool:
    """True para falhas temporárias que merecem nova tentativa (nunca pular).

    `OSError` cobre arquivo travado/disco; `sqlite3.OperationalError` só é
    transitória quando a mensagem denuncia lock/ocupado/disco/readonly.
    """
    if isinstance(exc, OSError):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        message = str(exc).lower()
        return any(marker in message for marker in TRANSIENT_SQLITE_MARKERS)
    return False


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
