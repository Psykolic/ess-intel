"""Download e importação do SDE fora da thread da interface.

O painel de primeira execução (`ui/sde_setup.py`) pede o SDE à CCP e importa
para o banco sem congelar a janela. Regras:

- a thread de trabalho não toca em Qt: entrega progresso e resultado por fila;
  a interface coleta num `QTimer` (mesmo desenho do `MapLayoutLoader`);
- a thread é daemon e fecha junto com a janela: o `close()` só cancela e para a
  coleta, sem esperar o download terminar;
- conexão SQLite própria, com transação única do importador; o pipeline ao vivo
  pode estar gravando no mesmo banco (WAL + espera por lock, com nova
  tentativa se o SQLite devolver "locked"/"busy");
- zip corrompido/interrompido nunca vira cache válido (`download_sde`).
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from ..db import Database
from ..db.repositories.sde import SdeImportBlocked, replace_topology
from ..sde.importer import parse_dataset
from ..sde.reader import (
    SdeDownloadCancelled,
    SdeReadError,
    download_sde,
    open_container,
)
from ..utils.logging import get_logger
from ..utils.paths import user_data_dir

log = get_logger("ui.sde_import")

SDE_DOWNLOAD_URL = (
    "https://developers.eveonline.com/static-data/"
    "eve-online-static-data-latest-yaml.zip"
)
PHASE_DOWNLOAD = "baixando"
PHASE_IMPORT = "importando"
CACHE_SUBDIR = "sde-cache"
POLL_MS = 50
LOCK_ATTEMPTS = 3


@dataclass(frozen=True)
class SdeProgress:
    """Andamento do trabalho (MB baixados ou fase de importação)."""

    phase: str
    downloaded: int = 0
    total: int | None = None


@dataclass(frozen=True)
class SdeImportResult:
    """Fim do trabalho: versão aplicada ou mensagem para a tela."""

    ok: bool
    version: object | None = None
    error: str | None = None
    cancelled: bool = False


class SdeImportCancelled(RuntimeError):
    """Trabalho cancelado (janela fechada antes do fim)."""


class SdeImportController(QObject):
    """Um download/importação por vez; entrega progresso e resultado à GUI."""

    progressed = Signal(object)   # SdeProgress
    finished = Signal(object)     # SdeImportResult

    def __init__(
        self,
        db_path: Path | str,
        *,
        url: str = SDE_DOWNLOAD_URL,
        cache_dir: Path | str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._db_path = Path(db_path)
        self._url = url
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._events: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self._generation = 0
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._drain)

    # ------------------------------------------------------------------ #
    # API da janela                                                       #
    # ------------------------------------------------------------------ #

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def thread(self) -> threading.Thread | None:
        """Thread de trabalho (testes e depuração)."""
        return self._thread

    def start(self) -> bool:
        """Começa o download; False quando já há um em andamento."""
        if self._closed or self.running:
            return False
        self._generation += 1
        self._cancelled.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(self._generation,),
            name=f"eve-intel-sde-{self._generation}",
            daemon=True,
        )
        self._thread.start()
        self._timer.start()
        return True

    def close(self) -> None:
        """Fecha a janela: cancela e para a coleta; não espera a thread."""
        self._closed = True
        self._cancelled.set()
        self._timer.stop()

    # ------------------------------------------------------------------ #
    # Thread de trabalho (sem Qt)                                         #
    # ------------------------------------------------------------------ #

    def _run(self, generation: int) -> None:
        try:
            cache = self._cache_dir or (user_data_dir(create=True) / CACHE_SUBDIR)

            def on_progress(downloaded: int, total: int | None) -> None:
                self._put(
                    generation,
                    "progress",
                    SdeProgress(PHASE_DOWNLOAD, downloaded=downloaded, total=total),
                )

            path = download_sde(
                self._url,
                cache,
                progress=on_progress,
                cancelled=self._cancelled.is_set,
            )
            if self._cancelled.is_set():
                raise SdeImportCancelled()

            self._put(generation, "progress", SdeProgress(PHASE_IMPORT))
            container = open_container(path)
            try:
                dataset = parse_dataset(container)
            finally:
                closer = getattr(container, "close", None)
                if closer is not None:
                    closer()
            if self._cancelled.is_set():
                raise SdeImportCancelled()

            version = _import_dataset(self._db_path, dataset)
            self._put(generation, "done", SdeImportResult(ok=True, version=version))
        except (SdeDownloadCancelled, SdeImportCancelled):
            self._put(
                generation, "done", SdeImportResult(ok=False, cancelled=True)
            )
        except Exception as exc:
            log.exception("download/importacao do SDE falhou")
            self._put(
                generation,
                "done",
                SdeImportResult(ok=False, error=_safe_message(exc)),
            )

    def _put(self, generation: int, kind: str, payload: object) -> None:
        self._events.put((generation, kind, payload))

    # ------------------------------------------------------------------ #
    # Coleta (thread da interface)                                        #
    # ------------------------------------------------------------------ #

    @Slot()
    def _drain(self) -> None:
        while True:
            try:
                generation, kind, payload = self._events.get_nowait()
            except queue.Empty:
                return
            if self._closed or generation != self._generation:
                continue
            if kind == "progress":
                self.progressed.emit(payload)
                continue
            self._timer.stop()
            self.finished.emit(payload)
            return


def _import_dataset(db_path: Path, dataset) -> object:
    """Grava o SDE numa conexão própria, esperando lock do pipeline ao vivo."""
    database = Database(db_path)
    try:
        conn = database.connect()
        conn.execute("PRAGMA busy_timeout=30000")
        return _replace_with_retry(conn, dataset)
    finally:
        database.close()


def _replace_with_retry(conn: sqlite3.Connection, dataset) -> object:
    for attempt in range(LOCK_ATTEMPTS):
        try:
            return replace_topology(conn, dataset)
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            busy = "locked" in message or "busy" in message
            if not busy or attempt == LOCK_ATTEMPTS - 1:
                raise
            time.sleep(0.25 * (attempt + 1))
    raise AssertionError("tentativas de importacao esgotadas")


def _safe_message(exc: BaseException) -> str:
    """Mensagem para a tela, em português e sem instrução de terminal."""
    if isinstance(exc, SdeImportBlocked):
        return (
            "Os dados do mapa não puderam ser aplicados: há informações que "
            "dependem dos dados atuais. Nada foi alterado."
        )
    if isinstance(exc, SdeReadError):
        return f"Falha ao obter os dados do mapa: {exc}"
    if isinstance(exc, sqlite3.OperationalError):
        return "O banco de dados está em uso; tente de novo em instantes."
    if isinstance(exc, OSError):
        return f"Falha ao gravar os dados do mapa no disco: {exc}"
    return f"Falha inesperada ao obter os dados do mapa: {type(exc).__name__}: {exc}"


__all__ = [
    "CACHE_SUBDIR",
    "PHASE_DOWNLOAD",
    "PHASE_IMPORT",
    "SDE_DOWNLOAD_URL",
    "SdeImportCancelled",
    "SdeImportController",
    "SdeImportResult",
    "SdeProgress",
]
