"""Protocolo de host do motor do ciclo (ESS-Intel, F1).

O motor (``TimerCycleMixin`` + ``TimerSyncMixin``) não conhece toolkit: tudo o
que ele pede à interface está aqui. A interface Tk (``evetimer.ui.timer``) e a
futura interface Qt implementam estes métodos; os testes usam ``FakeHost``.

Regras para quem implementar:

- ``after(ms, fn)`` agenda ``fn`` na thread da interface e devolve um id;
  ``after_cancel(id)`` cancela. Em Qt: ``QTimer`` filho do widget (morre com
  ele) — nunca um ``QTimer`` criado fora da thread da GUI.
- Callbacks das threads de Wallet/ESI chegam pelo ``after`` (Tk) ou por sinal
  enfileirado (Qt): o motor nunca toca widget fora da thread da interface.
- ``_host_errors``: exceções de widget/agenda já destruídos, engolidas pelo
  motor (Tk: ``tk.TclError``; Qt: ``RuntimeError``).
- Cores são **papéis** (``"fg_sync"``, ``"fg_hint"``, ``"fg_warn"``,
  ``"fg_alerta"``, ``"fg_live"``, ``"accent_alert"``); cada interface traduz
  para a sua paleta.
"""

from __future__ import annotations

import itertools
from typing import Callable, Protocol


class CycleHost(Protocol):
    """O que o motor do ciclo chama na interface."""

    _host_errors: tuple[type[BaseException], ...]

    def after(self, ms: int, fn: Callable[[], object]) -> object: ...
    def after_cancel(self, job: object) -> None: ...
    def _host_alive(self) -> bool: ...
    def _status(self, text: str, role: str | None = None) -> None: ...
    def _render(self) -> None: ...
    def _flash(self) -> None: ...
    def _beep(self, times: int) -> None: ...
    def _set_running_style(self, running: bool) -> None: ...
    def _show_confidence(self, text: str, role: str) -> None: ...
    def _show_error(self, title: str, message: str) -> None: ...
    # Desenho pedido pelo ``TimerEngineMixin`` (timer_engine):
    def _paint_status_role(self, text: str, role: str | None) -> None: ...
    def _repaint_status(self) -> None: ...
    def _has_status_area(self) -> bool: ...
    def _paint_intel(self) -> None: ...
    def _apply_intel_layout(self) -> None: ...


class FakeHost:
    """Host de teste: agenda manual (``run_due``) e registro do que foi mostrado.

    Herde com o host ANTES dos mixins (``class E(FakeHost, TimerSyncMixin)``):
    os padrões do ``TimerSyncMixin`` só servem a quem não implementa o protocolo.
    """

    _host_errors = (RuntimeError,)

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self.jobs: dict[int, tuple[int, Callable[[], object]]] = {}
        self.statuses: list[tuple[str, str | None]] = []
        self.running_style: bool | None = None
        self.confidence: tuple[str, str] | None = None
        self.errors: list[tuple[str, str]] = []
        self.beeps: list[int] = []
        self.renders = 0
        self.flashes = 0
        self.alive = True
        self.painted: list[tuple[str, str | None]] = []
        self.intel_paints = 0
        self.status_area = True

    def after(self, ms, fn):
        job = next(self._ids)
        self.jobs[job] = (int(ms), fn)
        return job

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def run_due(self) -> int:
        """Executa (uma vez) tudo o que está agendado; devolve quantos rodaram."""
        pending = list(self.jobs.items())
        self.jobs.clear()
        for _job, (_ms, fn) in pending:
            fn()
        return len(pending)

    def _host_alive(self):
        return self.alive

    def _status(self, text, role=None):
        self.statuses.append((text, role))

    def _render(self):
        self.renders += 1

    def _flash(self, step=0):
        self.flashes += 1

    def _beep(self, times=1):
        self.beeps.append(times)

    def _set_running_style(self, running):
        self.running_style = bool(running)

    def _show_confidence(self, text, role):
        self.confidence = (text, role)

    def _show_error(self, title, message):
        self.errors.append((title, message))

    def _paint_status_role(self, text, role):
        self.painted.append((text, role))

    def _repaint_status(self):
        self.painted.append((self._status_text, None))

    def _has_status_area(self):
        return self.status_area

    def _paint_intel(self):
        self.intel_paints += 1

    def _apply_intel_layout(self):
        pass
