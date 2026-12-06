"""Pipeline de intel contínuo (o `--process-logs` dentro da janela), sem Qt.

Uma rodada (`poll`) = watcher → processor → banco, como a CLI, mas:

- **varredura barata**: a pasta só é relida na partida, quando o mtime da
  própria pasta muda (arquivo novo = cliente que logou) ou a cada
  `rescan_seconds`; entre elas, só os tailers dos arquivos ativos;
- **só arquivos ativos** (`active_hours` de escrita recente): a pasta do EVE
  tem milhares de logs antigos;
- **falha isolada por arquivo**: uma linha que falha não trava os outros
  arquivos; é relida na rodada seguinte; cada erro distinto é logado uma vez;
- **sem som aqui**: os alertas voltam na `LiveRound` e quem toca é a thread
  gráfica (um som por alerta — o processor já garante um alerta por evento);
- pasta ausente não é erro fatal: o estado diz e a próxima varredura tenta de
  novo (o EVE pode criar a pasta depois).

A conexão de escrita é deste objeto (abre no primeiro `poll`, ou seja, na
thread que roda as rodadas) e nunca é a conexão de leitura da janela.
"""

from __future__ import annotations

import copy
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ..bridge import bridge_path, build_bridge, write_bridge
from ..config import Preferences
from ..db import Database
from ..logs.discover import eve_clock_now
from ..logs.watcher import ChatlogWatcher
from ..utils.logging import get_logger
from .alerts import AlertPlan, AlertPolicy
from .parser import parse_chat_line
from .pilot_log import EventTiming
from .processor import IntelProcessor
from .vocabulary import Vocabulary

log = get_logger("intel.live")

STATE_OK = "ok"
STATE_NO_FOLDER = "sem-pasta"
STATE_NO_SDE = "sem-sde"
STATE_ERROR = "erro"

BRIDGE_HEARTBEAT_SECONDS = 10.0
SUMMARY_INTERVAL_SECONDS = 300.0


@dataclass
class LiveRound:
    """Resultado de uma rodada (vai para a thread gráfica)."""

    state: str = STATE_OK
    folder: str | None = None
    files: int = 0
    file_names: tuple[str, ...] = ()
    channels: tuple[str, ...] = ()
    last_line_at: datetime | None = None
    lines: int = 0
    lines_skipped: int = 0
    events_new: int = 0
    alerts: list[tuple[int, AlertPlan]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # piloto: tempos de cada evento novo, mensagens que não viraram evento e
    # tokens de sistema não resolvidos (acumulado desde a última configuração)
    timings: list[EventTiming] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    unresolved_tokens: list[str] = field(default_factory=list)
    # último dict no schema de `build_bridge` montado pela pipeline (None antes
    # da primeira montagem); o app conjunto lê daqui em vez do arquivo
    bridge: dict | None = None

    @property
    def status_text(self) -> str:
        if self.state == STATE_NO_FOLDER:
            where = f" ({self.folder})" if self.folder else ""
            return f"ao vivo: pasta de chatlogs não encontrada{where} — configure em Canais"
        if self.state == STATE_NO_SDE:
            text = "ao vivo: SDE não importado — chatlogs lidos, sem sistemas"
            if self.lines_skipped:
                text += f" · {self.lines_skipped} linha(s) pulada(s)"
            return text
        if self.state == STATE_ERROR:
            text = f"ao vivo: erro — {self.errors[-1] if self.errors else 'desconhecido'}"
            if self.lines_skipped:
                text += f" · {self.lines_skipped} linha(s) pulada(s)"
            return text
        text = f"ao vivo: seguindo {self.files} arquivo(s) com escrita recente"
        if self.lines_skipped:
            text += f" · {self.lines_skipped} linha(s) pulada(s)"
        return text

    @property
    def short_state_text(self) -> str:
        """Estado em poucas palavras (a linha do rodapé da aba Intel)."""
        if self.state == STATE_NO_FOLDER:
            text = "ao vivo: pasta não encontrada"
        elif self.state == STATE_NO_SDE:
            text = "ao vivo: sem SDE"
        elif self.state == STATE_ERROR:
            text = "ao vivo: erro"
        else:
            text = "ao vivo"
        if self.lines_skipped:
            text += f" · {self.lines_skipped} pulada(s)"
        return text


class LivePipeline:
    def __init__(
        self,
        db_path: Path | str,
        prefs: Preferences,
        *,
        folder_resolver: Callable[[], Path | None] | None = None,
        vocabulary_loader: Callable[[Preferences], Vocabulary] | None = None,
        active_hours: float = 24.0,
        rescan_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        started_at: datetime | None = None,
        write_bridge_file: bool = True,
    ) -> None:
        self.db_path = Path(db_path)
        self._prefs = copy.deepcopy(prefs)
        self._folder_resolver = folder_resolver
        self._vocabulary_loader = vocabulary_loader or _load_vocabulary
        self.active_within = timedelta(hours=active_hours)
        self.rescan_seconds = rescan_seconds
        self._clock = clock
        self.started_at = started_at or eve_clock_now()   # hora do EVE, como o cabeçalho
        # O avulso continua gravando `ess-bridge.json`; o app conjunto (F4b)
        # desliga a gravação e lê o dict direto da rodada.
        self.write_bridge_file = write_bridge_file

        self._database: Database | None = None
        self._conn: sqlite3.Connection | None = None
        self._processor: IntelProcessor | None = None
        self._watcher: ChatlogWatcher | None = None
        self._folder: Path | None = None
        self._folder_mtime: float | None = None
        self._last_scan: float | None = None
        self._pending_alerts: list[tuple[int, AlertPlan]] = []
        self._timings: list[EventTiming] = []
        self._ignored: list[str] = []
        self._round_errors: list[str] = []
        self._logged_errors: set[str] = set()
        self._last_bridge_write: float | None = None
        self._bridge: dict | None = None
        self._dirty = True   # processor precisa ser (re)montado
        self._last_line_at: datetime | None = None
        self._logged_watch: tuple | None = None
        self._summary_at: float | None = None
        self._summary_baseline: dict[str, int] | None = None
        # deltas dos processors anteriores (prefs trocadas no meio da janela)
        self._summary_carry = _zero_counts()

    # ------------------------------------------------------------------ #
    # Configuração                                                        #
    # ------------------------------------------------------------------ #

    def configure(self, prefs: Preferences) -> None:
        """Prefs novas: remonta o processor; o watcher só se a pasta mudou."""
        old_folder = self._prefs.log_folder
        old_channels = list(self._prefs.channels)
        self._prefs = copy.deepcopy(prefs)
        self._dirty = True
        # A janela do resumo continua aberta: quem troca o processor
        # (`_ensure_processor`) acumula o que ele contou antes de recriar.
        if prefs.log_folder != old_folder or list(prefs.channels) != old_channels:
            self._watcher = None
            self._folder = None

    def _resolve_folder(self) -> Path | None:
        if self._prefs.log_folder:
            return Path(self._prefs.log_folder)
        if self._folder_resolver is not None:
            return self._folder_resolver()
        return None

    def _ensure_connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._database = Database(self.db_path)
            self._conn = self._database.connect()
        return self._conn

    def _ensure_processor(self, conn: sqlite3.Connection) -> IntelProcessor:
        if self._processor is None or self._dirty:
            # O processor novo zera os contadores; o que o anterior contou
            # desde o último marco vai para o acumulado (o prazo não reinicia).
            self._carry_summary_delta()
            self._processor = IntelProcessor(
                conn,
                vocabulary=self._vocabulary_loader(self._prefs),
                channels=self._prefs.channels or None,
                policy=AlertPolicy.from_prefs(self._prefs),
                player=None,   # som na thread gráfica
                on_alert=lambda event_id, plan: self._pending_alerts.append((event_id, plan)),
            )
            self._dirty = False
            self._summary_baseline = _stats_snapshot(self._processor)
        return self._processor

    # ------------------------------------------------------------------ #
    # Rodada                                                              #
    # ------------------------------------------------------------------ #

    def poll(self) -> LiveRound:
        self._pending_alerts = []
        self._round_errors = []
        self._timings = []
        self._ignored = []
        processor = None
        try:
            conn = self._ensure_connection()
            processor = self._ensure_processor(conn)
            # A janela do resumo abre ANTES de ler: as linhas da primeira
            # rodada entram no delta dos primeiros 5 min.
            self._open_summary_window(processor)
            has_sde = bool(getattr(processor.resolver, "is_ready", True))
            folder = self._resolve_folder()
            if folder is None or not folder.is_dir():
                self._watcher = None
                result = LiveRound(state=STATE_NO_FOLDER,
                                   folder=str(folder) if folder else None)
            else:
                if self._watcher is None or folder != self._folder:
                    self._start_watcher(conn, folder, processor)
                else:
                    self._maybe_rescan(folder)

                before_events = processor.stats.events_new
                emitted = self._watcher.poll_once()
                paths = self._watcher.active_paths()
                state = STATE_ERROR if self._round_errors else (
                    STATE_OK if has_sde else STATE_NO_SDE
                )
                result = LiveRound(
                    state=state,
                    folder=str(folder),
                    files=len(paths),
                    file_names=tuple(path.name for path in paths),
                    channels=tuple(self._watcher.active_channels()),
                    last_line_at=self._last_line_at,
                    lines=len(emitted),
                    lines_skipped=self._watcher.stats.lines_skipped,
                    events_new=processor.stats.events_new - before_events,
                    alerts=list(self._pending_alerts),
                    errors=list(self._round_errors),
                    timings=list(self._timings),
                    ignored=list(self._ignored),
                    unresolved_tokens=list(processor.stats.unresolved_tokens),
                )
        except (sqlite3.Error, OSError) as exc:
            self._note_error(f"{type(exc).__name__}: {exc}")
            result = LiveRound(state=STATE_ERROR, folder=str(self._folder or ""),
                               alerts=list(self._pending_alerts),
                               errors=list(self._round_errors))
        self._log_watch_state(result)
        if processor is not None:
            self._maybe_log_summary(processor)
        self._write_bridge_if_due()
        result.bridge = self._bridge
        return result

    def _log_watch_state(self, result: LiveRound) -> None:
        """Uma linha INFO por mudança: pasta, arquivos e canais seguidos."""
        signature = (
            result.state,
            result.folder,
            result.file_names,
            result.channels,
        )
        if signature == self._logged_watch:
            return
        self._logged_watch = signature
        if result.state == STATE_NO_FOLDER:
            where = result.folder or "não configurada"
            log.info("ao vivo: pasta de chatlogs não encontrada (%s)", where)
            return
        log.info(
            "ao vivo: pasta %s; seguindo %d arquivo(s) [%s]; canais [%s]",
            result.folder or "?",
            len(result.file_names),
            ", ".join(result.file_names) or "—",
            ", ".join(result.channels) or "—",
        )

    def _open_summary_window(self, processor: IntelProcessor) -> None:
        """Marca o início do resumo antes da leitura (a 1ª rodada conta)."""
        if self._summary_at is None:
            self._summary_at = self._clock()
        if self._summary_baseline is None:
            self._summary_baseline = _stats_snapshot(processor)

    def _carry_summary_delta(self) -> None:
        """Guarda no acumulado o que o processor atual contou desde o marco."""
        if self._processor is None or self._summary_baseline is None:
            return
        current = _stats_snapshot(self._processor)
        for key, value in current.items():
            self._summary_carry[key] += value - self._summary_baseline.get(key, 0)
        self._summary_baseline = current

    def _maybe_log_summary(self, processor: IntelProcessor) -> None:
        """Resumo dos contadores a cada 5 min (nada de conteúdo de chat)."""
        if self._summary_at is None or self._summary_baseline is None:
            return   # `_open_summary_window` já abriu antes da leitura
        now = self._clock()
        if now - self._summary_at < SUMMARY_INTERVAL_SECONDS:
            return
        current = _stats_snapshot(processor)
        delta = {
            key: self._summary_carry.get(key, 0)
            + current[key] - self._summary_baseline.get(key, 0)
            for key in current
        }
        log.info(
            "ao vivo: resumo de 5 min — %d linha(s) lida(s), %d mensagem(ns), "
            "%d sem sistema, %d de outro canal, %d sem SDE",
            delta["lines"],
            delta["messages"],
            delta["noise"],
            delta["other_channel"],
            delta["sde_missing"],
        )
        self._summary_at = now
        self._summary_baseline = current
        self._summary_carry = _zero_counts()

    def _write_bridge_if_due(self) -> None:
        """Alerta novo ou heartbeat de 10 s: remonta a ponte sem quebrar a rodada.

        O dict fica em ``self._bridge`` mesmo quando a gravação falha (ou está
        desligada em ``write_bridge_file=False``), para a rodada entregá-lo.
        """
        try:
            now = self._clock()
            if (
                not self._pending_alerts
                and self._last_bridge_write is not None
                and now - self._last_bridge_write < BRIDGE_HEARTBEAT_SECONDS
            ):
                return
            data = build_bridge(
                self._ensure_connection(), self._prefs, now=eve_clock_now()
            )
            self._bridge = data
            if self.write_bridge_file:
                write_bridge(bridge_path(), data)
        except Exception:
            log.exception("falha ao gravar a ponte de alertas (seguindo sem ponte)")
            return
        self._last_bridge_write = now

    def _start_watcher(self, conn, folder: Path, processor: IntelProcessor) -> None:
        self._folder = folder
        self._watcher = ChatlogWatcher(
            folder=folder,
            conn=conn,
            app_started_at=self.started_at,
            on_line=self._consume,
            on_error=lambda path, exc: self._note_error(f"{Path(path).name}: {exc}"),
            active_within=self.active_within,
            auto_discover=False,
            isolate_errors=True,
            one_per_channel=True,
            channels=frozenset(self._prefs.channels) if self._prefs.channels else None,
        )
        self._watcher.discover()
        self._folder_mtime = _mtime(folder)
        self._last_scan = self._clock()

    def _consume(self, line) -> None:
        """Uma linha: processa e anota o que o piloto mede (tempo, ignoradas)."""
        processor = self._processor
        message = parse_chat_line(line.text)
        if message is not None and message.eve_time is not None:
            self._last_line_at = message.eve_time
        messages, noise = processor.stats.messages, processor.stats.noise
        result = processor.process_line(line)
        if result is not None and result.new_event:
            now = time.time()
            written = _mtime(Path(line.path))
            self._timings.append(EventTiming(
                path=str(line.path), written_at=written if written is not None else now,
                read_at=now,
            ))
        elif processor.stats.messages > messages and processor.stats.noise > noise:
            self._ignored.append(line.text.strip())   # mensagem de chat sem sistema

    def _maybe_rescan(self, folder: Path) -> None:
        mtime = _mtime(folder)
        due = self._last_scan is None or self._clock() - self._last_scan >= self.rescan_seconds
        if mtime != self._folder_mtime or due:
            self._watcher.refresh()
            self._folder_mtime = mtime
            self._last_scan = self._clock()

    def _note_error(self, message: str) -> None:
        self._round_errors.append(message)
        if message not in self._logged_errors:   # repetição a cada 1 s não polui o log
            self._logged_errors.add(message)
            log.warning("pipeline ao vivo: %s", message)

    def close(self) -> None:
        self._watcher = None
        self._processor = None
        if self._database is not None:
            self._database.close()
        self._database = None
        self._conn = None


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _zero_counts() -> dict[str, int]:
    return {
        "lines": 0,
        "messages": 0,
        "noise": 0,
        "other_channel": 0,
        "sde_missing": 0,
    }


def _stats_snapshot(processor: IntelProcessor) -> dict[str, int]:
    stats = processor.stats
    return {
        "lines": stats.lines_seen,
        "messages": stats.messages,
        "noise": stats.noise,
        "other_channel": stats.other_channel,
        "sde_missing": stats.sde_missing,
    }


def _load_vocabulary(prefs: Preferences) -> Vocabulary:
    from ..utils import vocabulary_path

    return Vocabulary.load_or_seed(vocabulary_path(), seed=prefs.vocabulary)


__all__ = [
    "BRIDGE_HEARTBEAT_SECONDS",
    "SUMMARY_INTERVAL_SECONDS",
    "LivePipeline",
    "LiveRound",
    "STATE_ERROR",
    "STATE_NO_FOLDER",
    "STATE_NO_SDE",
    "STATE_OK",
]
