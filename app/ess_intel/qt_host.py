"""Agenda do host Qt: ``after``/``after_cancel`` sobre ``QTimer`` filhos.

O motor do ciclo agenda tudo por ``after(ms, fn)`` (contrato em
``evetimer.services.cycle_host``). Aqui cada chamada vira um ``QTimer`` de
disparo único, filho do widget (morre com ele), com ``Qt.PreciseTimer``: o
tique do ESS se alinha à virada do segundo e o timer grosso do Qt erra até 5%.

Depois de ``_close_schedule()`` nada novo é agendado e nada pendente dispara.
Deve ser chamado só da thread da interface (as threads de Wallet/ESI só fazem
``queue.put``; quem lê a fila é um callback agendado aqui).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer


class QtScheduleMixin:
    _host_errors = (RuntimeError,)

    def _init_schedule(self) -> None:
        self._after_ids = itertools.count(1)
        self._after_timers: dict[int, QTimer] = {}
        self._schedule_closed = False

    def after(self, ms: int, fn: Callable[[], object]) -> int | None:
        if self._schedule_closed:
            return None
        job = next(self._after_ids)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.timeout.connect(lambda: self._fire_after(job, fn))
        self._after_timers[job] = timer
        timer.start(max(0, int(ms)))
        return job

    def after_cancel(self, job: object) -> None:
        timer = self._after_timers.pop(job, None)  # type: ignore[arg-type]
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _fire_after(self, job: int, fn: Callable[[], object]) -> None:
        timer = self._after_timers.pop(job, None)
        if timer is None or self._schedule_closed:
            return
        timer.deleteLater()
        fn()

    def _pending_after(self) -> int:
        return len(self._after_timers)

    def _close_schedule(self) -> None:
        self._schedule_closed = True
        for job in list(self._after_timers):
            self.after_cancel(job)

    def _host_alive(self) -> bool:
        return not self._schedule_closed
