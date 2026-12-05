"""EVE Timer: core.timer."""

import math
import time
from evetimer.config.constants import ALERT_AT, TOTAL_SECONDS


def format_remaining(seconds, tenths=False):
    """Formata a contagem como ``MM:SS`` ou ``MM:SS.d`` (décimos, arredondando
    para cima para nunca mostrar menos tempo do que o real)."""
    value = max(0.0, float(seconds))
    if tenths:
        value = math.ceil(value * 10) / 10.0
        minutes, rest = divmod(value, 60.0)
        return f"{int(minutes):02d}:{rest:04.1f}"
    total = int(math.ceil(value))
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


class TimerCycleMixin:
    """Monotonic cycle transitions; rendering/scheduling are controller callbacks."""
    def start(self):
        if self.running: return
        if self.remaining <= 0:
            self._cycle_seconds = TOTAL_SECONDS
            self.remaining = TOTAL_SECONDS; self.alert_done = False
            self._paused_left = None; self._render()
        left = self._paused_left if self._paused_left is not None else float(self.remaining)
        self._paused_left = None; self.running = True
        self._deadline = time.monotonic() + left
        self._set_running_style(True)
        self._schedule()

    def pause(self):
        if not self.running: return
        if self._deadline is not None:
            left = max(0.0, self._deadline - time.monotonic())
            self._paused_left = left; self.remaining = max(0, math.ceil(left))
        self.running = False; self._deadline = None; self._cancel_job()
        self._set_running_style(False)
        self._render()

    def toggle(self): (self.pause if self.running else self.start)()

    def _tick(self):
        self._job = None
        if not self.running or self._deadline is None: return
        now = time.monotonic(); sl = self._deadline - now
        if sl <= 0:
            # The end of a predicted 20-minute cycle is NOT confirmation
            # of an ESS payout. Only explicit payout actions record one.
            # Advance from the previous absolute monotonic deadline to avoid
            # an extra second (or any callback latency) on every cycle.
            # F12 runs once for 15 minutes; all subsequent predicted cycles
            # return to the standard 20 minutes without recording a payout.
            self._cycle_seconds = TOTAL_SECONDS
            while self._deadline <= now:
                self._deadline += TOTAL_SECONDS
            self.remaining = max(1, math.ceil(self._deadline - now))
            self.alert_done = False
            self._render(); self._beep(4); self._schedule(); return
        self.remaining = max(1, math.ceil(sl)); self._render()
        if self.remaining <= ALERT_AT and not self.alert_done:
            self.alert_done = True; self._beep(3)
        self._schedule()

