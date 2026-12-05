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
from .pilot_log import EventTiming
from .processor import IntelProcessor
from .vocabulary import Vocabulary

log = get_logger("intel.live")

STATE_OK = "ok"
STATE_NO_FOLDER = "sem-pasta"
STATE_ERROR = "erro"

BRIDGE_HEARTBEAT_SECONDS = 10.0


@dataclass
class LiveRound:
    """Resultado de uma rodada (vai para a thread gráfica)."""

    state: str = STATE_OK
    folder: str | None = None
    files: int = 0
    lines: int = 0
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
        if self.state == STATE_ERROR:
            return f"ao vivo: erro — {self.errors[-1] if self.errors else 'desconhecido'}"
        return f"ao vivo: seguindo {self.files} arquivo(s) com escrita recente"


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

    # ------------------------------------------------------------------ #
    # Configuração                                                        #
    # ------------------------------------------------------------------ #

    def configure(self, prefs: Preferences) -> None:
        """Prefs novas: remonta o processor; o watcher só se a pasta mudou."""
        old_folder = self._prefs.log_folder
        old_channels = list(self._prefs.channels)
        self._prefs = copy.deepcopy(prefs)
        self._dirty = True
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
            self._processor = IntelProcessor(
                conn,
                vocabulary=self._vocabulary_loader(self._prefs),
                channels=self._prefs.channels or None,
                policy=AlertPolicy.from_prefs(self._prefs),
                player=None,   # som na thread gráfica
                on_alert=lambda event_id, plan: self._pending_alerts.append((event_id, plan)),
            )
            self._dirty = False
        return self._processor

    # ------------------------------------------------------------------ #
    # Rodada                                                              #
    # ------------------------------------------------------------------ #

    def poll(self) -> LiveRound:
        self._pending_alerts = []
        self._round_errors = []
        self._timings = []
        self._ignored = []
        try:
            conn = self._ensure_connection()
            processor = self._ensure_processor(conn)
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
                result = LiveRound(
                    state=STATE_ERROR if self._round_errors else STATE_OK,
                    folder=str(folder),
                    files=len(self._watcher.active_paths()),
                    lines=len(emitted),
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
        self._write_bridge_if_due()
        result.bridge = self._bridge
        return result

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


def _load_vocabulary(prefs: Preferences) -> Vocabulary:
    from ..utils import vocabulary_path

    return Vocabulary.load_or_seed(vocabulary_path(), seed=prefs.vocabulary)


__all__ = [
    "BRIDGE_HEARTBEAT_SECONDS",
    "LivePipeline",
    "LiveRound",
    "STATE_ERROR",
    "STATE_NO_FOLDER",
    "STATE_OK",
]
