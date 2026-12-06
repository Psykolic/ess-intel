"""Cálculo da disposição do mapa fora da thread da interface.

`build_layout` + `box_layout` levam ~1 s e, na thread da interface, congelavam a
janela na abertura, na troca de modo, na troca de home e ao aplicar a
configuração. Este módulo faz o mesmo cálculo numa thread de trabalho e devolve
o resultado para a interface por um temporizador de coleta.

Regras:

- a thread não toca em Qt nem em sqlite: recebe o `MapData` já montado;
- `box_layout` aquece o cache de memória (seguro entre threads); o
  `MapScene.rebuild` da interface depois só lê o cache;
- cada pedido tem uma geração; resposta de geração antiga é descartada;
- a thread é daemon: fechar a janela com o cálculo em andamento não segura o
  processo nem envia sinal a objeto destruído (o coletor é um QTimer da
  interface e para junto com ele).
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Slot

from ..map import boxlayout
from ..map.data import MapData
from ..map.renderer import MapLayout, build_layout
from ..utils.logging import get_logger

log = get_logger("ui.map_layout")

POLL_MS = 10


class MapLayoutLoader(QObject):
    """Um cálculo por pedido; só o resultado do pedido mais novo é entregue."""

    def __init__(
        self,
        on_ready: Callable[[MapData, MapLayout], None],
        parent=None,
        *,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_ready = on_ready
        self._on_error = on_error
        self._results: queue.Queue[
            tuple[int, MapData | None, MapLayout | None, Exception | None]
        ] = queue.Queue()
        self._generation = 0
        self._finished = 0
        self._state_lock = threading.Lock()   # par resultado/finalização com o coletor
        self._closed = False
        self._threads: list[threading.Thread] = []
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._drain)
        # o coletor só roda enquanto há pedido em voo (pedido inicia o timer)

    @property
    def generation(self) -> int:
        """Geração do pedido mais recente (testes e depuração)."""
        return self._generation

    @property
    def threads(self) -> tuple[threading.Thread, ...]:
        """Threads de cálculo ainda referenciadas (todas daemon)."""
        return tuple(self._threads)

    def request(self, data: MapData, mode: str, max_jumps: int) -> int:
        """Agenda o cálculo e volta na hora; devolve a geração do pedido."""
        if self._closed:
            return self._generation
        self._generation += 1
        generation = self._generation
        self._threads = [thread for thread in self._threads if thread.is_alive()]
        thread = threading.Thread(
            target=self._compute,
            args=(generation, data, mode, max_jumps),
            name=f"eve-intel-map-{generation}",
            daemon=True,
        )
        self._threads.append(thread)
        thread.start()
        self._timer.start()
        return generation

    def close(self) -> None:
        """Para a coleta e invalida o que estiver em voo (thread daemon segue)."""
        self._closed = True
        self._generation += 1
        self._timer.stop()

    # ------------------------------------------------------------------ #
    # Thread de trabalho (nenhum objeto Qt/sqlite aqui)                    #
    # ------------------------------------------------------------------ #

    def _compute(
        self,
        generation: int,
        data: MapData,
        mode: str,
        max_jumps: int,
    ) -> None:
        try:
            layout = build_layout(
                data.systems,
                data.gates,
                data.home_id,
                mode=mode,
                max_jumps=max_jumps,
            )
            boxlayout.box_layout(layout)   # aquece o cache lido pelo rebuild
        except Exception as exc:   # a interface decide o que fazer; nada explode
            result: tuple[int, MapData | None, MapLayout | None, Exception | None] = (
                generation,
                None,
                None,
                exc,
            )
        else:
            result = (generation, data, layout, None)
        with self._state_lock:   # o coletor só para quando vê este resultado
            self._results.put(result)
            self._finished += 1

    # ------------------------------------------------------------------ #
    # Coleta (thread da interface)                                         #
    # ------------------------------------------------------------------ #

    @Slot()
    def _drain(self) -> None:
        while True:
            try:
                generation, data, layout, error = self._results.get_nowait()
            except queue.Empty:
                with self._state_lock:
                    if (self._finished >= self._generation
                            and self._results.empty()):
                        self._timer.stop()   # nada em voo: não acorda a interface
                return
            if self._closed or generation != self._generation:
                continue   # pedido antigo (troca rápida de modo/home): descarta
            if error is not None:
                log.error("layout do mapa falhou: %s", error, exc_info=error)
                if self._on_error is not None:
                    self._on_error(error)
                continue
            self._on_ready(data, layout)


__all__ = ["MapLayoutLoader", "POLL_MS"]
