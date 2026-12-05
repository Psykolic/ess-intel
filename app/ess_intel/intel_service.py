"""Dono do intel dentro do ESS-Intel (F4b).

O shell cria o serviço **na abertura** do app. Ele reproduz o bootstrap do EVE
Intel avulso (logging, preferências e schema do banco) e sobe a janela do intel
com o pipeline ao vivo **sem mostrá-la**: som, faixa de radar e pipeline
funcionam escondidos.

A ponte ``ess-bridge.json`` não é gravada pelo app conjunto (o avulso continua
sendo o dono dela). O serviço guarda o último ``LiveRound.bridge`` e expõe
``source()`` — chamável seguro entre threads que devolve a mesma tripla de
``read_bridge``/``parse_bridge``. Antes da primeira montagem devolve
``("off", [], None)``; parado, o horário do dict envelhece e vira ``"stale"``.

Convivência:

- ``ess-bridge.json`` fresco (EVE Intel avulso aberto): não sobe o intel; a
  fonte lê o arquivo.
- ``QLockFile`` preso na pasta de dados (outro ESS-Intel): idem.
- falha no bootstrap (banco, prefs, import): registra o motivo, a fonte lê o
  arquivo e o cronômetro abre normalmente.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

LOCK_FILENAME = "ess-intel.lock"


class _BridgeSource:
    """Chamável entregue ao cronômetro/Dashboard, com o dono do som junto."""

    def __init__(self, service: IntelService) -> None:
        self._service = service

    @property
    def owns_sound(self) -> bool:
        """True quando o intel está no app (o beep do cronômetro fica mudo)."""
        return self._service.owns_sound

    def __call__(self) -> tuple:
        return self._service._read_source()


class IntelService:
    """Dono opcional do EVE Intel dentro do app conjunto."""

    def __init__(
        self,
        *,
        data_dir_resolver: Callable[[], Path] | None = None,
        folder_resolver: Callable[[], Path | None] | None = None,
    ) -> None:
        # Injetáveis nos testes: nunca tocar a pasta real do usuário.
        self._data_dir_resolver = data_dir_resolver
        self._folder_resolver = folder_resolver
        self._bridge_lock = threading.Lock()
        self._last_bridge: dict | None = None
        self._source_mode = "file"   # "file" = read_bridge; "memory" = intel no app
        self._reason = ""
        self._window = None
        self._lock = None
        self._lock_path: Path | None = None
        self._logging_ready = False
        self._started = False
        self.source = _BridgeSource(self)
        self.read = self.source
        self._start()

    # ------------------------------------------------------------------ #
    # Estado público                                                      #
    # ------------------------------------------------------------------ #

    @property
    def window(self):
        """A janela do intel (None quando não subiu)."""
        return self._window

    @property
    def running(self) -> bool:
        """True quando o intel está rodando dentro deste app."""
        return self._window is not None

    @property
    def owns_sound(self) -> bool:
        """Com o intel no app o som é dele; o beep do cronômetro fica mudo."""
        return self.running

    @property
    def reason(self) -> str:
        """Motivo em texto quando o intel não subiu (vazio quando subiu)."""
        return self._reason

    @property
    def lock_path(self) -> Path | None:
        """Caminho do QLockFile usado contra uma segunda instância do app."""
        return self._lock_path

    def _read_source(self) -> tuple:
        """Leitura do intel para o cronômetro e o Dashboard (seguro entre threads)."""
        if self._source_mode == "file":
            try:
                from evetimer.services.intel_bridge import read_bridge

                return read_bridge()
            except Exception:
                return "off", [], None
        with self._bridge_lock:
            payload = self._last_bridge
        if payload is None:
            return "off", [], None
        try:
            from evetimer.services.intel_bridge import parse_bridge

            # Sem ``now`` congelado: o ``written_at`` do dict envelhece de
            # verdade quando o pipeline para (vira "stale" em 60 s).
            return parse_bridge(payload)
        except Exception:
            return "off", [], None

    def __call__(self) -> tuple:
        return self._read_source()

    # ------------------------------------------------------------------ #
    # Bootstrap                                                           #
    # ------------------------------------------------------------------ #

    def _start(self) -> None:
        if self._started:
            return
        self._started = True
        try:
            # O EVE Intel avulso aberto deixa a ponte fresca: nada a subir.
            from evetimer.services.intel_bridge import read_bridge

            if read_bridge()[0] == "ok":
                self._reason = ("EVE Intel avulso aberto (ponte fresca): "
                                "lendo a ponte em disco")
                return
            self._start_intel()
        except Exception as exc:
            self._fail(exc)

    def _start_intel(self) -> None:
        from PySide6.QtCore import QLockFile
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:   # sem Qt não há janela a esconder
            self._reason = "intel indisponível: interface Qt não iniciada"
            return

        data_dir = self._resolve_data_dir()
        self._lock_path = data_dir / LOCK_FILENAME
        lock = QLockFile(str(self._lock_path))
        if not lock.tryLock(0):
            self._reason = "outro ESS-Intel aberto: lendo a ponte em disco"
            return
        self._lock = lock

        prefs, db_file = self._bootstrap(data_dir)

        from eve_intel.ui.main_window import MainWindow

        window = MainWindow(
            prefs=prefs,
            db_path=db_file,
            live=True,
            live_folder_resolver=self._folder_resolver,
            write_bridge_file=False,   # a ponte em disco é do avulso
            embedded=True,             # o tema é do ESS-Intel; nunca apply_theme
        )
        window.live_round.connect(self._on_round)
        self._window = window
        self._source_mode = "memory"
        self._reason = ""

    def _resolve_data_dir(self) -> Path:
        if self._data_dir_resolver is not None:
            data_dir = Path(self._data_dir_resolver())
            data_dir.mkdir(parents=True, exist_ok=True)
            return data_dir
        from eve_intel.utils.paths import user_data_dir

        return user_data_dir(create=True)

    def _bootstrap(self, data_dir: Path) -> tuple:
        """Mesmo bootstrap de ``eve_intel.app.main``/``_run_gui`` (sem CLI/Qt)."""
        from eve_intel.config import Preferences
        from eve_intel.db import Database
        from eve_intel.utils.logging import setup_logging

        if self._data_dir_resolver is None:
            from eve_intel.utils.paths import db_path, logs_dir, prefs_path

            prefs_file = prefs_path(create=True)
            log_dir = logs_dir(create=True)
            db_file = db_path(create=True)
        else:
            data_dir.mkdir(parents=True, exist_ok=True)
            prefs_file = data_dir / "prefs.json"
            log_dir = data_dir / "logs"
            db_file = data_dir / "intel.db"

        prefs = Preferences.load(prefs_file)
        setup_logging(log_dir, level=prefs.log_level)
        self._logging_ready = True

        database = Database(db_file)
        try:
            conn = database.connect()
            database.init_schema(conn)
        finally:
            database.close()
        return prefs, db_file

    # ------------------------------------------------------------------ #
    # Rodadas e encerramento                                              #
    # ------------------------------------------------------------------ #

    def _on_round(self, result) -> None:
        """Cada ``LiveRound``: guarda a ponte em memória (sem tocar no disco)."""
        bridge = getattr(result, "bridge", None)
        if bridge is None:
            return
        with self._bridge_lock:
            self._last_bridge = bridge

    def shutdown(self, timeout_ms: int = 5000) -> bool:
        """Para tudo na ordem: pipeline/radar/conexão e então solta a trava.

        O ``closeEvent`` da janela do intel já para o ``LiveController``
        (esperando a thread), fecha a faixa de radar e a conexão de leitura.
        Depois disso soltamos o ``QLockFile``. Sem QThread destruída rodando.
        """
        if not self._started:
            return True
        self._started = False
        window, self._window = self._window, None
        finished = True
        if window is not None:
            live = getattr(window, "_live", None)
            if live is not None:   # 1º: para o pipeline e espera a thread
                with suppress(Exception):
                    live.stop(timeout_ms)
            # 2º e 3º: o closeEvent fecha a faixa de radar e a conexão.
            with suppress(Exception):
                window.close()
            if live is not None:
                try:
                    finished = bool(live.is_finished())
                except Exception:
                    finished = False
        self._release_lock()
        if self._logging_ready:
            with suppress(Exception):
                from eve_intel.utils.logging import reset_logging

                reset_logging()
            self._logging_ready = False
        return finished

    def _release_lock(self) -> None:
        lock, self._lock = self._lock, None
        if lock is not None:
            with suppress(Exception):
                lock.unlock()

    def _fail(self, exc: BaseException) -> None:
        """Falha no bootstrap: cronômetro segue; fonte volta ao arquivo."""
        self._reason = f"intel indisponível: {type(exc).__name__}: {exc}"
        window, self._window = self._window, None
        if window is not None:
            with suppress(Exception):
                window.close()
        self._release_lock()
        self._source_mode = "file"
        if self._logging_ready:
            with suppress(Exception):
                from eve_intel.utils.logging import reset_logging

                reset_logging()
            self._logging_ready = False


__all__ = ["IntelService", "LOCK_FILENAME"]
