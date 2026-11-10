"""EVE Timer: services.synchronization."""

from datetime import datetime, timedelta, timezone
import math
import os
import time
import tkinter as tk
from evetimer.config.constants import ALERT_AT, TOTAL_SECONDS, _BOUNTY_RE
from evetimer.config.storage import _log
from evetimer.config.theme import TEMA
from evetimer.core.confidence import _assess_sync_confidence
from evetimer.core.timekeeping import _extract_ts, _remaining_from_payout
from evetimer.services.clock import _sane_now_eve
from evetimer.services.gamelogs import _count_burst_waves, find_latest_log
from evetimer.services.payouts import _register_burst, _register_payout


class TimerSyncMixin:
    """Bounty observation and explicit synchronization, independent of layout."""
    def _record_payout(self, ts, kind):
        try: _register_payout(ts, kind, self.char_name)
        except Exception as exc: _log(f"[payout] erro ({kind}): {exc}")

    def _refresh_log_path(self):
        if not self.char_name: return
        newest = find_latest_log(self.char_name, self.log_path)
        if newest and newest != self.log_path:
            _log(f"[detect] log mudou: {self.log_path} -> {newest}")
            self.log_path = newest

    def _detect_from_log(self):
        """Compatibilidade: não recuperar nem recalcular a âncora automaticamente.

        Apenas F6/F7/F11/F12 podem corrigir um ciclo já iniciado.
        O primeiro bounty NOVO é detectado exclusivamente pelo watcher.
        """
        if not self.running and self._first_anchor is None:
            self._update_status("aguardando primeiro bounty · F11 manual", TEMA["fg_hint"])

    def _start_log_watch(self):
        self._stop_log_watch()
        if not self.sync_info or not self.log_path: return
        try: self._watch_offset = os.path.getsize(self.log_path)
        except OSError: self._watch_offset = 0
        self._watch_buffer = b""; self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._log_observation_ok = os.path.isfile(self.log_path)
        self._update_confidence_indicator()
        self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch)

    def _stop_log_watch(self):
        if self._watch_job is not None:
            try: self.after_cancel(self._watch_job)
            except tk.TclError: pass
            self._watch_job = None

    def _poll_log_watch(self):
        self._watch_job = None
        if not self.sync_info or not self.winfo_exists(): return
        if not self.log_path:
            self._log_observation_ok = False
            self._update_confidence_indicator()
            self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch); return
        previous = self.log_path; self._refresh_log_path()
        if self.log_path != previous:
            # A fresh Gamelog may already contain its first bounty before the
            # next 3-second poll. Read it, but reject stale events below.
            self._watch_offset = 0
            self._watch_buffer = b""; self._watch_recent_bounties = []; self._last_burst_ts = None
        try:
            size = os.path.getsize(self.log_path)
            self._log_observation_ok = True
            if size < self._watch_offset:
                self._watch_offset = 0; self._watch_buffer = b""
            if size > self._watch_offset:
                with open(self.log_path, "rb") as f:
                    f.seek(self._watch_offset); chunk = f.read(size - self._watch_offset)
                self._watch_offset = size
                data = self._watch_buffer + chunk
                lines = data.split(b"\n")
                self._watch_buffer = lines.pop() if lines else b""
                for raw_line in lines:
                    line = raw_line.decode("utf-8", errors="ignore").rstrip("\r")
                    if not _BOUNTY_RE.search(line): continue
                    ts = _extract_ts(line)
                    if ts is None: continue
                    # Atualiza somente a evidência de atividade; nunca a âncora.
                    # Rotação/truncamento pode reapresentar bounties históricos.
                    now_eve, _, _ = _sane_now_eve(self.log_path)
                    age = (now_eve - ts).total_seconds()
                    if -5 <= age <= 120:
                        self._last_bounty_mono = time.monotonic() - max(0.0, age)
                    self._watch_recent_bounties.append(ts)
                    if len(self._watch_recent_bounties) > 300:
                        self._watch_recent_bounties = self._watch_recent_bounties[-300:]
                    burst = _count_burst_waves(self._watch_recent_bounties)
                    if burst and burst.get("last_ts") != self._last_burst_ts:
                        self._last_burst_ts = burst.get("last_ts")
                        try:
                            bts = datetime.strptime(burst["last_ts"], "%Y-%m-%dT%H:%M:%S")
                            _register_burst(bts, burst, self.char_name)
                            # Burst telemetry is independent of clock sync.
                            # Do not overwrite an active cycle's status.
                            if not self.running:
                                self._update_status(
                                    f"⚠ burst · {burst['waves']} waves · {burst['duration_s']}s",
                                    TEMA["accent_alert"])
                        except (ValueError, KeyError): pass
                    if not self.running and self._first_anchor is None:
                        self._start_from_first_bounty(ts)
        except OSError:
            self._log_observation_ok = False
        self._update_confidence_indicator()
        self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch)

    def _start_from_first_bounty(self, ts):
        """Start once from a NEW bounty; never adjust an existing cycle.

        EVE Gamelogs use UTC timestamps. Bound their age so a rotated or
        truncated file cannot start a cycle using historic entries.
        """
        if self.running or self._first_anchor is not None:
            return
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        age = (now_eve - ts).total_seconds()
        # Allow modest buffering/clock rounding, never historical session data.
        if not (-5 <= age <= 120):
            _log(f"[auto-start] bounty ignorado: idade={age:+.1f}s")
            return
        _log(f"[auto-start] primeiro bounty UTC={ts} atraso={age:.1f}s delta={delta:+.1f}s")
        # Alguns Gamelogs chegam alguns segundos à frente do relógio local.
        # Não mostrar erro de referência futura para essa pequena tolerância.
        self._apply_anchor(min(ts, now_eve), source="log-watch")

    def _on_time_input(self, ts):
        """F11: prevalece sobre Gamelog/automático, sem registrar payout."""
        self._refresh_log_path()
        self._apply_anchor(ts, source="manual-reference")

    def _on_register_payout(self, ts):
        self._record_payout(ts, "manual"); self._refresh_log_path()
        self._apply_anchor(ts, source="manual-payout")

    def _apply_anchor(self, anchor_ts, source="log"):
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        try:
            left = _remaining_from_payout(anchor_ts, now_eve)
        except ValueError as exc:
            _log(f"[sync] referência inválida: {exc}")
            from tkinter import messagebox
            messagebox.showerror("EVE Timer — horário inválido", str(exc),
                                 parent=self.master)
            return
        self._first_anchor = anchor_ts; self._latest_anchor_source = source
        self.remaining = max(1, math.ceil(left))
        _log(f"[sync] source={source} remaining={self.remaining}s utc_delta={delta:+.1f}s")
        if source == "payout-burst":
            self._update_status(f"⚠ burst · EVE {anchor_ts:%H:%M:%S}", TEMA["accent_alert"])
        elif source == "manual-reference":
            self._update_status(f"F11 sincronizado · EVE {anchor_ts:%H:%M:%S}", TEMA["fg_sync"])
        elif source in ("payout-store", "manual", "manual-payout", "sync-now", "payout-received"):
            self._update_status(f"{source} · EVE {anchor_ts:%H:%M:%S}", TEMA["fg_sync"])
        else:
            if self.remaining < (TOTAL_SECONDS - 100):
                self._update_status(f"⚠ âncora imprecisa · EVE {anchor_ts:%H:%M:%S} · F11",
                                    TEMA["accent_alert"])
            else:
                self._update_status(f"EVE {anchor_ts:%H:%M:%S}", TEMA["fg_live"])
        self._cancel_job(); self.running = True; self._paused_left = None
        self.alert_done = self.remaining <= ALERT_AT
        self._deadline = time.monotonic() + left
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._render(); self._update_confidence_indicator(); self._schedule()

    def _register_irregular_payout(self):
        now_eve, _, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        self._record_payout(now_eve, "irregular")
        self._cancel_job(); self._paused_left = None
        if self.sync_info and self.log_path:
            self._refresh_log_path(); self._first_anchor = now_eve
        else: self._first_anchor = None
        self._latest_anchor_source = "irregular"
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + TOTAL_SECONDS; self.running = True
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        at = f"EVE {now_eve:%H:%M:%S}" if self._first_anchor else "agora"
        self._update_status(f"⚠ 15min · {at}", TEMA["accent_alert"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()

    def _new_cycle_payout(self):
        now_eve, delta, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        _log(f"[payout-received] anchor={now_eve:%H:%M:%S} delta={delta:+.1f}s")
        self._record_payout(now_eve, "payout-received")
        self._cancel_job(); self._paused_left = None
        if self.sync_info and self.log_path: self._refresh_log_path()
        self._first_anchor = now_eve if self.sync_info else None
        self._latest_anchor_source = "payout-received"
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + TOTAL_SECONDS; self.running = True
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._update_status(f"payout recebido · EVE {now_eve:%H:%M:%S}", TEMA["fg_sync"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()

    def _confidence_details(self):
        if not self.sync_info:
            return "Modo manual: nenhuma validação de payout pelos Gamelogs."
        if self._confidence_state is None:
            self._update_confidence_indicator()
        return self._confidence_state[1] if self._confidence_state else "Sem informação de sincronização."

    def _update_confidence_indicator(self):
        if not self.sync_info: return
        observed_from = (self._last_bounty_mono if self._last_bounty_mono is not None
                         else self._watch_since_mono)
        idle = max(0.0, time.monotonic() - observed_from)
        state = _assess_sync_confidence(
            self._latest_anchor_source, self._first_anchor is not None,
            idle_seconds=idle, log_available=self._log_observation_ok)
        changed = (state[0] != (self._confidence_state or (None,))[0])
        self._confidence_state = state
        if self.confidence_label is not None:
            try:
                # Badge curto também no modo ultra compacto; detalhes no hover.
                self.confidence_label.config(text=state[0], fg=TEMA[state[2]])
            except tk.TclError: pass
        if changed:
            _log(f"[confidence] {state[0]}: {state[1]}")
            if state[0] in ("INCERTO", "SEM LOG"):
                self._update_status("⚠ " + state[0].lower() + " · F11 corrige", TEMA[state[2]])

