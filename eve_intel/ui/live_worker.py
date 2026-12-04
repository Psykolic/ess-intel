"""Thread do pipeline ao vivo: roda `LivePipeline.poll` a cada segundo.

`LiveWorker` vive numa `QThread` (timer criado lá dentro, em `start`);
`LiveController` fica na thread gráfica, fala com o worker só por sinais
enfileirados e devolve cada `LiveRound` por `round_done`. Ordem de parada
(`stop`): worker para o timer e fecha a conexão de escrita → a thread sai →
`wait`. Uma QThread destruída rodando derruba o processo na saída.
"""

from __future__ import annotations

import copy
from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from ..config import Preferences
from ..intel.live import LivePipeline, LiveRound
from ..utils.logging import get_logger

log = get_logger("ui.live")

POLL_MS = 1000


class LiveWorker(QObject):
    round_done = Signal(object)    # LiveRound
    stopped = Signal()

    def __init__(self, pipeline: LivePipeline, interval_ms: int = POLL_MS) -> None:
        super().__init__()
        self.pipeline = pipeline
        self.interval_ms = interval_ms
        self._timer: QTimer | None = None

    @Slot()
    def start(self) -> None:
        self._timer = QTimer(self)
        self._timer.setInterval(self.interval_ms)
        self._timer.timeout.connect(self.tick)
        self._timer.start()
        self.tick()

    @Slot()
    def tick(self) -> None:
        try:
            result = self.pipeline.poll()
        except Exception as exc:   # nada derruba a thread; a GUI mostra o estado
            log.exception("pipeline ao vivo: falha inesperada")
            result = LiveRound(state="erro", errors=[f"{type(exc).__name__}: {exc}"])
        self.round_done.emit(result)

    @Slot(object)
    def reconfigure(self, prefs: Preferences) -> None:
        self.pipeline.configure(prefs)

    @Slot()
    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        self.pipeline.close()
        self.stopped.emit()
        thread = QThread.currentThread()
        if thread is not None:
            thread.quit()


class LiveController(QObject):
    """Dono da thread; vive na thread gráfica."""

    round_done = Signal(object)
    _reconfigure = Signal(object)
    _stop = Signal()

    def __init__(
        self,
        pipeline_factory: Callable[[], LivePipeline],
        *,
        interval_ms: int = POLL_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._thread = QThread()
        self._thread.setObjectName("eve-intel-live")
        self.worker = LiveWorker(pipeline_factory(), interval_ms)
        self.worker.moveToThread(self._thread)
        self._thread.started.connect(self.worker.start)
        self.worker.round_done.connect(self.round_done)
        self._reconfigure.connect(self.worker.reconfigure)
        self._stop.connect(self.worker.stop)
        self._running = False

    def start(self) -> None:
        if not self._running:
            self._running = True
            self._thread.start()

    def reconfigure(self, prefs: Preferences) -> None:
        self._reconfigure.emit(copy.deepcopy(prefs))

    def stop(self, timeout_ms: int = 5000) -> bool:
        """Para a thread e espera; True se terminou dentro do prazo."""
        if not self._running:
            return True
        self._running = False
        self._stop.emit()
        finished = self._thread.wait(timeout_ms)
        if not finished:
            log.warning("pipeline ao vivo: thread não terminou em %d ms", timeout_ms)
            self._thread.quit()
            finished = self._thread.wait(1000)
        return bool(finished)

    @property
    def running(self) -> bool:
        return self._running and self._thread.isRunning()

    def is_finished(self) -> bool:
        return self._thread.isFinished()


__all__ = ["LiveController", "LiveWorker", "POLL_MS"]
