"""Parte do cronômetro que não depende de toolkit (ESS-Intel, F1b).

``TimerEngineMixin`` junta o que antes vivia no ``TimerFrame`` (Tk) e não
desenha nada: estado inicial, sequência de partida e parada, agenda do tique,
gravação periódica do estado, leitura da linha de intel, calibração do relógio
e diagnóstico Δ log×PC. A interface Tk e a interface Qt herdam este mixin e
implementam só o desenho (protocolo em ``cycle_host``).

Além do protocolo do motor do ciclo, o host implementa aqui:

- ``_paint_status_role(text, role)``: pinta a pill de status sem registrar o
  texto como último evento do ciclo (o Δ do relógio usa isso);
- ``_repaint_status()``: volta a pill para o último evento do ciclo;
- ``_has_status_area()``: há pill de status no modo visual atual;
- ``_paint_intel()`` e ``_apply_intel_layout()``: desenham a linha de intel.
"""

from __future__ import annotations

import math
import queue
import threading
import time

from evetimer.config.constants import ALERT_AT, TOTAL_SECONDS
from evetimer.config.storage import _load_config, update_config
from evetimer.core.cycle import IDLE
from evetimer.log import _log
from evetimer.services.alerts import beep
from evetimer.services.clock import _estimate_now, _utc_now_corrected
from evetimer.services.clock_sync import measure_esi_clock_offset
from evetimer.services.intel_bridge import IntelMonitor, format_intel_line, read_bridge

INTEL_POLL_MS = 3000
STATE_SAVE_MS = 15000
TIME_DIAG_MS = 3000
VISUAL_MODES = ("full", "compact", "ultra")


def wallet_phase_suffix(owner):
    """Marca curta e persistente quando a Wallet indica fase deslocada.

    Função de módulo (e não método) para funcionar com qualquer objeto que
    empreste os métodos de status do cronômetro (Tk ou Qt).
    """
    div = getattr(owner, "_wallet_phase_divergence_s", None)
    return "" if div is None else f" · ⚠ fase deslocada {div:+.0f}s"


def timer_role(remaining):
    """Papel de cor do cronômetro (mesmos limiares de ``ui.theme._timer_color``)."""
    if remaining > int(TOTAL_SECONDS * 0.75): return "fg_normal"
    if remaining > int(TOTAL_SECONDS * 0.5): return "fg_warn"
    if remaining > ALERT_AT: return "fg_orange"
    return "fg_alerta"


def initial_status_role(owner):
    """Papel de cor do status inicial (fonte única para Tk e Qt)."""
    if owner.sync_info:
        if owner._first_anchor is None: return "fg_hint"
        source = owner._latest_anchor_source
        if source == "wallet": return "fg_live"
        if source in ("wallet-wait", "payout-burst"): return "accent_alert"
        if source in ("resume", "rollover"): return "fg_sync"
        return "fg_live"
    return "fg_live" if owner.running else "fg_hint"


class TimerEngineMixin:
    """Estado e agenda do cronômetro, sem widget."""

    # --- estado -----------------------------------------------------------
    def _init_engine_state(self, sync, cfg, intel_source=None, intel_beep=None):
        # Fonte do intel: chamavel sem argumentos que devolve a mesma tripla de
        # ``read_bridge``. ``None`` = le o arquivo-ponte (avulso); o app conjunto
        # injeta a leitura em memoria (F4b). ``intel_beep`` só substitui a config
        # quando o intel roda dentro do app (o som é dele; a config não muda).
        self.intel_source = intel_source
        self.sync_info = sync
        self.char_name = sync["name"] if sync else None
        self.log_path = sync["path"] if sync else None
        self.remaining = TOTAL_SECONDS; self._cycle_seconds = TOTAL_SECONDS
        self.running = False; self.alert_done = False
        self._first_anchor = None; self._latest_anchor_source = None
        self._deadline = None; self._paused_left = None
        self._job = None; self._flash_job = None; self._diag_job = None
        self._state_job = None; self._cal_job = None
        self._cycle_phase = IDLE
        self._anchor_utc = None
        self._wallet_last = None
        self._wallet_cycle = TOTAL_SECONDS
        self._wallet_queue = queue.Queue()
        self._wallet_job = None
        self._wallet_poll_job = None
        self._payout_job = None
        self._wallet_inflight = False
        self._wallet_seq = 0
        self._wallet_failures = 0
        self._wallet_error = None
        self._wallet_pending = False
        self._pending_kill = None
        self._wallet_retry_started = None
        self._watch_job = None; self._watch_offset = 0; self._watch_buffer = b""
        self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_interval_ms = 3000
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._last_combat_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self._status_text = None
        self._status_color = None
        self._status_at = 0.0
        self._clock_diag = None
        # Aviso persistente: a Wallet indica fase deslocada e o cronômetro foi mantido.
        self._wallet_phase_divergence_s = None
        self._wallet_payout_ts = None
        self._diag_pill = False
        self._intel_text = ""
        self._intel_level = "nada"
        self._intel_job = None
        self._intel_queue = queue.Queue()
        self._intel_inflight = False
        self._intel_monitor = IntelMonitor()
        self._intel_beep = (bool(cfg.get("intel_bridge_beep", False))
                            if intel_beep is None else bool(intel_beep))
        self.visual_mode = cfg.get("visual_mode", "full")
        if self.visual_mode not in VISUAL_MODES: self.visual_mode = "full"
        self._cycle_mode = cfg.get("cycle_mode", "log_wallet")
        if self._cycle_mode not in ("log_wallet", "legacy"):
            self._cycle_mode = "log_wallet"

    # --- partida e parada -------------------------------------------------
    def _start_engine(self):
        """Retoma o ciclo e liga as observações (chamar com a interface pronta)."""
        restored = self._restore_cycle()
        if self.sync_info:
            # Automatic start is deliberately armed only for NEW bounty lines.
            # Historic log/payout/burst timestamps must not move the clock.
            if not restored:
                hint = ("aguardando primeira kill · Wallet confirma o payout"
                        if self._cycle_mode == "log_wallet"
                        else "aguardando primeiro bounty novo · Reload reinicia")
                self._status(hint, "fg_hint")
            self._start_log_watch()
            if self._cycle_mode == "log_wallet":
                self._request_wallet(force=True)
                self._start_wallet_poll()
        self._start_intel_watch()
        self._state_job = self.after(STATE_SAVE_MS, self._save_state_tick)
        if self.sync_info and self.log_path:
            self._start_time_diag()

    def _stop_engine(self):
        """Para observações, grava o estado e cancela toda agenda pendente."""
        self._stop_log_watch()
        self._stop_wallet_poll()
        self._stop_intel_watch()
        self._persist_cycle_state()
        for j in (self._flash_job, self._job, self._diag_job,
                  self._state_job, self._cal_job, self._wallet_job,
                  self._payout_job, self._wallet_poll_job):
            if j is not None:
                try: self.after_cancel(j)
                except self._host_errors: pass
        # Nenhum id pendurado: o smoke de GUI (tests/gui) verifica a invariante.
        self._job = None
        self._flash_job = self._diag_job = self._state_job = None
        self._cal_job = self._wallet_job = self._payout_job = None

    # --- agenda do tique --------------------------------------------------
    def _cancel_job(self):
        if self._job is not None:
            try: self.after_cancel(self._job)
            except self._host_errors: pass
            self._job = None

    def _schedule(self):
        self._cancel_job()
        if not self.running or self._deadline is None: return
        sl = self._deadline - time.monotonic()
        if sl <= 0: d = 1
        elif sl <= 10:
            # Nos últimos 10 s a tela mostra décimos: acorda a cada 100 ms.
            d = max(1, min(100, math.ceil((sl * 10 - math.floor(sl * 10)) * 100)))
        else:
            ds = max(1, math.ceil(sl))
            d = max(1, min(1000, math.ceil((sl - (ds - 1)) * 1000)))
        self._job = self.after(d, self._tick)

    def _save_state_tick(self):
        self._state_job = None
        try:
            self._persist_cycle_state()
            self._state_job = self.after(STATE_SAVE_MS, self._save_state_tick)
        except self._host_errors:
            pass

    def _beep(self, count):
        beep(count)

    # --- status -----------------------------------------------------------
    def _initial_status_base(self):
        if self.sync_info:
            if self._first_anchor is None: return "aguardando bounty"
            if self._latest_anchor_source == "wallet": return "wallet"
            if self._latest_anchor_source == "wallet-wait": return "confirmando"
            if self._latest_anchor_source == "resume": return "retomado"
            if self._latest_anchor_source == "rollover": return "ciclo"
            if self._latest_anchor_source == "payout-burst": return "⚠ burst"
            return "sincronizado"
        return "correndo" if self.running else "pronto"

    def _status_details(self):
        text = getattr(self, "_status_text", None)
        if not text:
            text = (self._confidence_details() if self.sync_info
                    else "Sem status: o cronômetro não tem observação automática.")
        diag = getattr(self, "_clock_diag", None)
        div = getattr(self, "_wallet_phase_divergence_s", None)
        if div is not None:
            ts = getattr(self, "_wallet_payout_ts", None)
            quando = f" (payout {ts:%H:%M:%S} UTC)" if ts is not None else ""
            text = (f"{text}\n⚠ Wallet indica fase deslocada {div:+.0f}s{quando}. "
                    "Cronômetro mantido; use Reload logo após o próximo payout.")
        return f"{text}\n{diag}" if diag else text

    def _start_time_diag(self): self._update_time_diag()

    def _update_time_diag(self):
        if self._diag_job is not None:
            try: self.after_cancel(self._diag_job)
            except self._host_errors: pass
            self._diag_job = None
        if not self.sync_info or not self.log_path or not self._has_status_area(): return
        mode = _load_config().get('time_source', 'auto')
        if mode == 'pc':
            self._diag_job = self.after(TIME_DIAG_MS, self._update_time_diag); return
        try:
            delta = (_estimate_now(self.log_path) - _utc_now_corrected()).total_seconds()
            warn = abs(delta) >= 5
            # Fica sempre no tooltip do selo/cronômetro, mesmo quando a pill
            # está mostrando um evento do ciclo.
            self._clock_diag = f"Δ {delta:+.0f}s log vs PC" if warn else None
            if warn:
                recent = time.monotonic() - getattr(self, "_status_at", 0.0)
                if not self._diag_pill and recent > 10:
                    self._diag_pill = True
                    role = "fg_alerta" if abs(delta) < 60 else "btn_danger"
                    self._paint_status_role(f"⚠ {self._clock_diag}", role)
            elif self._diag_pill:
                self._diag_pill = False
                self._repaint_status()
        except self._host_errors: return
        except Exception: pass
        self._diag_job = self.after(TIME_DIAG_MS, self._update_time_diag)

    def _calibrate_clock(self):
        if self._cal_job is not None: return
        self._status("calibrando relógio via ESI…", "fg_hint")
        result = {}
        def worker():
            try: result["value"] = measure_esi_clock_offset()
            except Exception as exc: result["error"] = str(exc)
        threading.Thread(target=worker, daemon=True).start()
        def poll():
            if not result:
                try: self._cal_job = self.after(120, poll)
                except self._host_errors: self._cal_job = None
                return
            self._cal_job = None
            if "error" in result:
                _log(f"[clock] calibração falhou: {result['error']}")
                self._status("calibração indisponível · relógio do Gamelog mantido",
                             "fg_alerta")
                return
            offset, rtt = result["value"]
            # O cabeçalho Date tem resolução de 1 s: correções menores que 1 s
            # são ruído de medição e não devem piorar um PC já sincronizado.
            applied = offset if abs(offset) >= 1.0 else 0.0
            update_config(clock_offset_s=round(applied, 3))
            _log(f"[clock] offset={offset:+.3f}s aplicado={applied:+.3f}s "
                 f"rtt={rtt * 1000:.0f}ms")
            if applied:
                self._status(
                    f"relógio calibrado · Δ {offset:+.1f}s · RTT {rtt * 1000:.0f}ms",
                    "fg_sync")
            else:
                self._status(
                    f"relógio já sincronizado · Δ {offset:+.2f}s (sem correção)",
                    "fg_live")
        self._cal_job = self.after(120, poll)

    # --- linha de intel (arquivo-ponte; em memória a partir da F4) --------
    def _start_intel_watch(self):
        self._stop_intel_watch()
        self._intel_poll()

    def _stop_intel_watch(self):
        if self._intel_job is not None:
            try: self.after_cancel(self._intel_job)
            except self._host_errors: pass
            self._intel_job = None

    def _intel_poll(self):
        self._intel_job = None
        if self._intel_inflight:
            self._intel_job = self.after(INTEL_POLL_MS, self._intel_poll)
            return
        self._intel_inflight = True
        q = self._intel_queue
        source = getattr(self, "intel_source", None)

        def worker():
            try: q.put(source() if source is not None else read_bridge())
            except Exception: q.put(("off", [], None))

        threading.Thread(target=worker, daemon=True).start()
        self._intel_job = self.after(100, self._intel_apply)

    def _intel_apply(self):
        self._intel_job = None
        try: estado, alertas, _home = self._intel_queue.get_nowait()
        except queue.Empty:
            self._intel_job = self.after(100, self._intel_apply)
            return
        self._intel_inflight = False
        novos = self._intel_monitor.register(alertas)
        if self._intel_beep and novos:
            # Vários event_id novos na mesma leitura: um único beep(2).
            self._beep(2)
        self._intel_text, self._intel_level = format_intel_line(estado, alertas)
        self._paint_intel()
        self._apply_intel_layout()
        try: self._intel_job = self.after(INTEL_POLL_MS, self._intel_poll)
        except self._host_errors: self._intel_job = None
