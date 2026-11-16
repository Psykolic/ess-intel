"""EVE Timer: services.clock."""

import math
import os
import time
from datetime import timedelta
from evetimer.log import _log
from evetimer.config.storage import _load_config
from evetimer.core.timekeeping import _extract_ts, _utc_now


def _latest_log_timestamp(log_file, tail_bytes=16384):
    try:
        size = os.path.getsize(log_file)
        with open(log_file, "rb") as f:
            f.seek(max(0, size - tail_bytes))
            data = f.read()
    except OSError: return None
    text = data.decode("utf-8", errors="ignore")
    for line in reversed(text.splitlines()):
        ts = _extract_ts(line)
        if ts is not None: return ts
    return None


def _clock_offset():
    """Desvio calibrado do PC em segundos (limitado a ±5 min)."""
    try:
        offset = float(_load_config().get('clock_offset_s', 0.0))
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(offset): return 0.0
    return max(-300.0, min(300.0, offset))


def _utc_now_corrected():
    """UTC do PC com a calibração opcional aplicada."""
    offset = _clock_offset()
    if not offset: return _utc_now()
    return _utc_now() + timedelta(seconds=offset)


def _estimate_now(log_file=None):
    if log_file:
        try:
            age = time.time() - os.path.getmtime(log_file)
            if 0 <= age <= 3600:
                latest = _latest_log_timestamp(log_file)
                if latest is not None: return latest + timedelta(seconds=age)
        except OSError: pass
    return _utc_now_corrected()


def _sane_now_eve(log_path, tolerance_s=5.0):
    if not log_path: return _utc_now_corrected(), 0.0, 'pc_no_log'
    now_log = _estimate_now(log_path)
    now_pc = _utc_now_corrected()
    delta = (now_log - now_pc).total_seconds()
    mode = _load_config().get('time_source', 'auto')
    if mode == 'log': return now_log, delta, 'log_forced'
    if mode == 'pc': return now_pc, 0.0, 'pc_forced'
    if abs(delta) <= tolerance_s: return now_log, delta, 'log'
    _log(f"[time] delta={delta:+.1f}s → usando PC")
    return now_pc, 0.0, 'pc_override'
