"""EVE Timer: services.synchronization.

Coordena o ciclo ESS em duas fontes complementares:

- Gamelog: primeira kill de cada ciclo (âncora) e atividade;
- Wallet ESI: confirmação de que o payout aconteceu (``bounty_prizes``).

A máquina de estados fica em ``core.cycle``; este módulo só liga os eventos
do Tkinter, do watcher e da Wallet a ela. O modo ``legacy`` preserva o
comportamento anterior (âncora na primeira bounty nova, rollover de 20 min).
"""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import math
import os
import queue
import threading
import time
import tkinter as tk

from evetimer.config.constants import (ALERT_AT, SESSION_ACTIVE_SECONDS,
                                       TOTAL_SECONDS, IRREGULAR_SECONDS,
                                       _BOUNTY_RE)
from evetimer.log import _log
from evetimer.config.storage import _load_config
from evetimer.config.theme import TEMA
from evetimer.core.confidence import _assess_sync_confidence
from evetimer.core.metrics import wallet_age_line
from evetimer.core.cycle import (ACTIVE, IDLE, WAIT_PAYOUT, WAIT_GRACE_S,
                                 plan_from_kill)
from evetimer.core.session import startup_plan, valid_cycle
from evetimer.core.timekeeping import _extract_ts, _remaining_from_payout
from evetimer.core.timer import format_remaining
from evetimer.services.clock import _sane_now_eve, _utc_now_corrected
from evetimer.services.economy import PAYOUT_NET_RATE
from evetimer.services.esi_payouts import character_id_for, summarize as wallet_summary
from evetimer.services.gamelogs import (_count_burst_waves, bounty_gross_between,
                                        find_latest_log, first_bounty_after,
                                        npc_combat_target, read_recent_bounty_run)
from evetimer.services.payouts import _register_burst, _register_payout
from evetimer.services.session_state import (build_state, clear_state, load_state,
                                              save_state, state_path)


# Cadência de consulta à Wallet. A confirmação é condicional (If-None-Match),
# então o custo real é baixo; ainda assim, ficar longe da virada não precisa
# de 1 requisição por minuto.
WALLET_POLL_NEAR_S = 60          # perto do prazo ou aguardando payout
WALLET_POLL_ACTIVE_S = 120       # ciclo em andamento, longe da virada
WALLET_POLL_IDLE_S = 300         # sem ciclo ativo
WALLET_POLL_FAIL_S = 300         # depois de 3 falhas seguidas
WALLET_POLL_NEAR_WINDOW_S = 120

# Se a requisição não voltar nesse tempo, ela é abandonada: melhor tentar de
# novo do que ficar sem confirmação de payout.
WALLET_REQUEST_TIMEOUT_S = 45

# Um Reload seguido de payout na Wallet dentro desta janela é o mesmo evento: o
# selo passa a WALLET sem mover o cronômetro (o Reload já declarou o payout).
DECLARED_PAYOUT_TOLERANCE_S = 180

# Sincronização pela Wallet durante a sessão. O cache do ESI pode entregar o
# payout com ~1 h de atraso; a fase projetada a partir dele é confiável quando
# o intervalo é pequeno. Acima desta tolerância o relógio NÃO é movido (pode
# ter havido pausa ou ciclo de 15 min no meio): o app só registra a divergência.
WALLET_SYNC_TOLERANCE_S = 15

# Comparação do crédito ESI com 54% dos bounties do intervalo no Gamelog.
WALLET_VALUE_TOLERANCE = Decimal("0.02")


class TimerSyncMixin:
    """Bounty observation, cycle state machine and Wallet confirmation."""

    # ------------------------------------------------------------------ utils
    def _mode(self):
        return getattr(self, "_cycle_mode", "legacy")

    def _phase(self):
        return getattr(self, "_cycle_phase", None)

    def _set_phase(self, phase):
        self._cycle_phase = phase

    def _record_payout(self, ts, kind):
        try: _register_payout(ts, kind, self.char_name)
        except Exception as exc: _log(f"[payout] erro ({kind}): {exc}")

    def _refresh_log_path(self):
        if not self.char_name: return
        newest = find_latest_log(self.char_name, self.log_path)
        if newest and newest != self.log_path:
            _log(f"[detect] log mudou: {self.log_path} -> {newest}")
            self.log_path = newest

    def _wallet_enabled(self):
        return (self._mode() == "log_wallet" and bool(self.sync_info)
                and bool(self.char_name))

    def _predicted_cycle(self):
        try: cycle = int(getattr(self, "_wallet_cycle", TOTAL_SECONDS))
        except (TypeError, ValueError): cycle = TOTAL_SECONDS
        return cycle if cycle in (TOTAL_SECONDS, IRREGULAR_SECONDS) else TOTAL_SECONDS

    # ---------------------------------------------------------------- watcher
    def _start_log_watch(self):
        self._stop_log_watch()
        if not self.sync_info or not self.log_path: return
        try: self._watch_offset = os.path.getsize(self.log_path)
        except OSError: self._watch_offset = 0
        self._watch_buffer = b""; self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._last_combat_mono = None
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
                now_eve = None
                for raw_line in lines:
                    line = raw_line.decode("utf-8", errors="ignore").rstrip("\r")
                    is_bounty = bool(_BOUNTY_RE.search(line))
                    is_combat = "(combat)" in line
                    if not is_bounty and not is_combat: continue
                    ts = _extract_ts(line)
                    if ts is None: continue
                    # Uma leitura por poll: uma rajada de kills não deve custar
                    # uma varredura do Gamelog por linha.
                    if now_eve is None:
                        now_eve, _, _ = _sane_now_eve(self.log_path)
                    age = (now_eve - ts).total_seconds()
                    if -5 <= age <= 120:
                        stamp = time.monotonic() - max(0.0, age)
                        if is_bounty:
                            self._last_bounty_mono = stamp
                        # Combate com não-capsuleer: gatilho do log-off timer
                        # e sinal de que a sessão de ratting está ativa.
                        if is_combat and npc_combat_target(line):
                            self._last_combat_mono = stamp
                    if not is_bounty: continue
                    self._watch_recent_bounties.append(ts)
                    if len(self._watch_recent_bounties) > 300:
                        self._watch_recent_bounties = self._watch_recent_bounties[-300:]
                    burst = _count_burst_waves(self._watch_recent_bounties)
                    if burst and burst.get("last_ts") != self._last_burst_ts:
                        self._last_burst_ts = burst.get("last_ts")
                        try:
                            bts = datetime.strptime(burst["last_ts"], "%Y-%m-%dT%H:%M:%S")
                            _register_burst(bts, burst, self.char_name)
                            if not self.running:
                                self._update_status(
                                    f"⚠ burst · {burst['waves']} waves · {burst['duration_s']}s",
                                    TEMA["accent_alert"])
                        except (ValueError, KeyError): pass
                    self._observe_bounty(ts)
        except OSError:
            self._log_observation_ok = False
        self._update_confidence_indicator()
        self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch)

    def _observe_bounty(self, ts):
        """Uma kill nova. No modo Wallet ela só ancora se o ciclo está IDLE."""
        if self._mode() == "log_wallet":
            phase = self._phase()
            if phase in (None, IDLE):
                self._start_cycle_from_kill(ts, source="log-watch")
            elif phase == WAIT_PAYOUT:
                # A kill durante a confirmação pertence ao próximo ciclo.
                if getattr(self, "_pending_kill", None) is None:
                    self._pending_kill = ts
                # O jogador voltou a matar: retoma o loop agora, sem esperar a
                # Wallet (a confirmação depois só refina a âncora).
                self._start_rollover_cycle(anchor=ts)
            return
        if not self.running and self._first_anchor is None:
            self._start_from_first_bounty(ts)

    def _start_from_first_bounty(self, ts):
        """Modo legado: inicia uma única vez a partir de uma bounty nova."""
        if self.running or self._first_anchor is not None:
            return
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        age = (now_eve - ts).total_seconds()
        if not (-5 <= age <= 120):
            _log(f"[auto-start] bounty ignorado: idade={age:+.1f}s")
            return
        _log(f"[auto-start] primeiro bounty UTC={ts} atraso={age:.1f}s delta={delta:+.1f}s")
        self._apply_anchor(min(ts, now_eve), source="log-watch")

    # -------------------------------------------------------- cycle lifecycle
    def _start_cycle_from_kill(self, ts, source="log-watch", now_eve=None):
        """Ancora o ciclo na primeira kill e agenda o payout."""
        if now_eve is None:
            now_eve, _, _ = _sane_now_eve(self.log_path if self.sync_info else None)
        ts = min(ts, now_eve)
        cycle = (self._predicted_cycle()
                 if source in ("wallet", "log-watch", "rollover")
                 else TOTAL_SECONDS)
        phase, deadline_utc = plan_from_kill(ts, now_eve, cycle)
        left = ((deadline_utc - now_eve).total_seconds()
                if deadline_utc is not None else 0.0)
        self._anchor_utc = ts
        self._first_anchor = ts
        self._latest_anchor_source = source
        self._cycle_seconds = cycle
        self._pending_kill = None
        self._cancel_job(); self._paused_left = None
        if phase == ACTIVE:
            self._set_phase(ACTIVE)
            self.running = True
            self._deadline = time.monotonic() + left
            self.remaining = max(1, math.ceil(left))
            self.alert_done = self.remaining <= ALERT_AT
            if self.start_btn is not None:
                self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            label = "wallet" if source == "wallet" else "ciclo"
            self._update_status(
                f"{label} · EVE {ts:%H:%M:%S} · {cycle // 60}min", TEMA["fg_live"])
            _log(f"[cycle] ACTIVE anchor={ts:%H:%M:%S} cycle={cycle}s "
                 f"left={left:.1f}s source={source}")
            self._render(); self._update_confidence_indicator()
            self._schedule()
        elif phase == WAIT_PAYOUT:
            self._set_phase(WAIT_PAYOUT)
            self.running = False
            self._deadline = None
            self.remaining = 0
            self.alert_done = True
            self._latest_anchor_source = "wallet-wait"
            self._update_status(
                f"prazo vencido · confirmando payout · EVE {ts:%H:%M:%S}",
                TEMA["accent_alert"])
            self._wallet_retry_started = time.monotonic()
            self._request_wallet(force=True)
            self._schedule_payout_retry()
            _log(f"[cycle] WAIT_PAYOUT anchor={ts:%H:%M:%S} left={left:.1f}s")
            self._render(); self._update_confidence_indicator()
        else:
            self._reset_idle("ciclo encerrado · aguardando primeira kill")
            return
        self._persist_cycle_state()

    def _clear_wallet_phase_warning(self, reason):
        """Limpa o aviso persistente de fase deslocada (só registra se estava ativo)."""
        if getattr(self, "_wallet_phase_divergence_s", None) is None:
            return
        self._wallet_phase_divergence_s = None
        self._wallet_payout_ts = None
        _log(f"[sync] AVISO limpo: {reason}")

    def _reset_idle(self, text, color=None):
        self._clear_wallet_phase_warning("cronômetro parado")
        self._cancel_job()
        self._cancel_payout_retry()
        self._set_phase(IDLE)
        self._anchor_utc = None; self._first_anchor = None
        self._latest_anchor_source = None
        self.running = False; self._deadline = None; self._paused_left = None
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        if self.start_btn is not None:
            self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._update_status(text, color or TEMA["fg_hint"])
        self._render(); self._update_confidence_indicator()
        self._persist_cycle_state()

    def _apply_anchor(self, anchor_ts, source="log"):
        """Modo legado: ancora pelo primeiro bounty novo."""
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        try:
            left = _remaining_from_payout(anchor_ts, now_eve)
        except ValueError as exc:
            _log(f"[sync] referência inválida: {exc}")
            from tkinter import messagebox
            messagebox.showerror("EVE Timer — horário inválido", str(exc),
                                 parent=self.master)
            return
        self._first_anchor = anchor_ts; self._anchor_utc = anchor_ts
        self._latest_anchor_source = source
        self._set_phase(ACTIVE)
        self._cycle_seconds = TOTAL_SECONDS
        self.remaining = max(1, math.ceil(left))
        _log(f"[sync] source={source} remaining={self.remaining}s utc_delta={delta:+.1f}s")
        if source == "log-watch":
            if self.remaining < (TOTAL_SECONDS - 100):
                self._update_status(f"⚠ âncora estimada · EVE {anchor_ts:%H:%M:%S}",
                                    TEMA["accent_alert"])
            else:
                self._update_status(f"EVE {anchor_ts:%H:%M:%S}", TEMA["fg_live"])
        else:
            self._update_status(f"{source} · EVE {anchor_ts:%H:%M:%S}", TEMA["fg_sync"])
        self._cancel_job(); self.running = True; self._paused_left = None
        self.alert_done = self.remaining <= ALERT_AT
        self._deadline = time.monotonic() + left
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._render(); self._update_confidence_indicator(); self._schedule()
        self._persist_cycle_state()

    def _register_irregular_payout(self):
        now_eve, _, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        self._record_payout(now_eve, "irregular")
        self._cancel_job(); self._paused_left = None
        self._first_anchor = now_eve; self._anchor_utc = now_eve
        self._latest_anchor_source = "irregular"
        self._set_phase(ACTIVE)
        self._cycle_seconds = IRREGULAR_SECONDS
        self.remaining = IRREGULAR_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + IRREGULAR_SECONDS; self.running = True
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        at = f"EVE {now_eve:%H:%M:%S}" if self._first_anchor else "agora"
        self._update_status(f"⚠ ciclo excepcional 15min · {at}", TEMA["accent_alert"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()
        self._persist_cycle_state()

    def _reload_timer(self):
        """Reload reinicia uma fase ativa; em IDLE preserva o modelo do Reload."""
        self._new_cycle_payout(restart_active=self._phase() == ACTIVE)

    def _new_cycle_payout(self, restart_active=False):
        """Reload: confirma o payout. Com atividade recente inicia 20:00 agora;
        sem atividade, espera a primeira kill (modelo do ciclo ESS)."""
        now_eve, delta, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        _log(f"[payout-received] anchor={now_eve:%H:%M:%S} delta={delta:+.1f}s")
        self._record_payout(now_eve, "payout-received")
        self._clear_wallet_phase_warning("Reload")
        self._cancel_job(); self._paused_left = None
        if self.sync_info and self.log_path: self._refresh_log_path()
        if not restart_active and self._mode() == "log_wallet" and not self._recent_activity(90):
            self._reset_idle("✓ payout confirmado · aguardando primeira kill",
                             TEMA["fg_sync"])
            return
        self._first_anchor = now_eve if self.sync_info else None
        self._anchor_utc = now_eve
        self._latest_anchor_source = "payout-received"
        self._set_phase(ACTIVE)
        self._cycle_seconds = TOTAL_SECONDS
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + TOTAL_SECONDS; self.running = True
        self._pending_kill = None
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._update_status(f"payout recebido · EVE {now_eve:%H:%M:%S}", TEMA["fg_sync"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()
        self._persist_cycle_state()

    def _recent_kill(self, within_s=90):
        last = getattr(self, "_last_bounty_mono", None)
        return (last is not None
                and (time.monotonic() - last) <= within_s)

    def _recent_activity(self, within_s=SESSION_ACTIVE_SECONDS):
        """Sessão ativa: combate com NPC (log-off timer) ou bounty recentes.

        O combate é o gatilho que o próprio cliente usa para a causa "Combat
        with a non-capsuleer"; ele aparece ~2 s antes da linha de bounty e é
        muito mais denso, então é o melhor sinal de que a sessão continua.
        """
        marks = [mark for mark in (getattr(self, "_last_combat_mono", None),
                                   getattr(self, "_last_bounty_mono", None))
                 if mark is not None]
        if not marks: return False
        return (time.monotonic() - max(marks)) <= within_s

    def start(self):
        """F8/manual no modo Wallet: IDLE/WAIT iniciam um ciclo manual."""
        if self._mode() == "log_wallet" and self._phase() in (IDLE, WAIT_PAYOUT) \
                and not self.running and getattr(self, "_paused_left", None) is None:
            now_eve, _, _ = _sane_now_eve(
                self.log_path if self.sync_info else None)
            self._start_cycle_from_kill(now_eve, source="manual",
                                        now_eve=now_eve)
            return
        super().start()

    def _tick(self):
        """No modo Wallet o vencimento pede confirmação em vez de rolar cego."""
        if (self._mode() == "log_wallet" and self._phase() == ACTIVE
                and self.running and self._deadline is not None
                and self._deadline - time.monotonic() <= 0):
            self._on_cycle_deadline()
            return
        super()._tick()

    def _on_cycle_deadline(self):
        if self._recent_activity():
            # Sessão de ratting em andamento: o ciclo continua sem parar. A
            # Wallet confirma o payout depois e apenas refina a âncora.
            self._start_rollover_cycle()
            return
        self._cancel_job()
        self._set_phase(WAIT_PAYOUT)
        self.running = False
        self._deadline = None
        self._paused_left = None
        self.remaining = 0
        self.alert_done = True
        self._latest_anchor_source = "wallet-wait"
        if self.start_btn is not None:
            self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._update_status("⏱ prazo vencido · confirmando payout na Wallet…",
                            TEMA["accent_alert"])
        self._render(); self._update_confidence_indicator()
        self._beep(4)
        _log("[cycle] prazo vencido; aguardando confirmação da Wallet")
        self._wallet_retry_started = time.monotonic()
        self._request_wallet(force=True)
        self._schedule_payout_retry()
        self._persist_cycle_state()

    def _start_rollover_cycle(self, anchor=None):
        """Loop da sessão: o ciclo seguinte começa na hora, sem esperar a Wallet.

        A âncora é a primeira kill após o prazo anterior (o payout ocorreu ali);
        se o log não tiver essa kill, usa o instante atual. A confirmação da
        Wallet, quando chegar, reancora no ponto exato.
        """
        now_eve, _, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        if anchor is None and self.log_path and self._anchor_utc is not None:
            boundary = self._anchor_utc + timedelta(seconds=self._cycle_seconds)
            anchor = first_bounty_after(self.log_path, boundary)
        if anchor is None or anchor > now_eve:
            anchor = now_eve
        _log(f"[cycle] rollover em {anchor:%H:%M:%S}; ciclo contínuo da sessão")
        self._beep(2)
        self._start_cycle_from_kill(anchor, source="rollover", now_eve=now_eve)

    # --------------------------------------------------------------- wallet
    def _wallet_queue_ref(self):
        q = getattr(self, "_wallet_queue", None)
        if q is None:
            q = queue.Queue()
            self._wallet_queue = q
        return q

    def _request_wallet(self, force=False):
        """Consulta a Wallet em thread separada; nunca bloqueia o Tk."""
        if not self._wallet_enabled(): return
        if getattr(self, "_wallet_inflight", False):
            started = getattr(self, "_wallet_started", None)
            if started is None or time.monotonic() - started <= WALLET_REQUEST_TIMEOUT_S:
                self._wallet_pending = True
                return
            # Requisição anterior sem resposta: abandona e tenta de novo.
            _log("[wallet] requisição anterior sem resposta; nova tentativa")
            self._wallet_inflight = False
            self._wallet_started = None
        cid = character_id_for(self.char_name)
        if not cid:
            self._on_wallet_error("personagem sem autorização ESI")
            return
        client_id = str(_load_config().get("esi_client_id", "")).strip()
        if not client_id:
            self._on_wallet_error("esi_client_id ausente")
            return
        q = self._wallet_queue_ref()
        self._wallet_inflight = True
        self._wallet_started = time.monotonic()
        self._wallet_seq = getattr(self, "_wallet_seq", 0) + 1
        seq = self._wallet_seq

        def worker():
            try: snapshot = wallet_summary(client_id, cid, force=force)
            except Exception as exc:
                q.put((seq, None, f"{type(exc).__name__}: {exc}"))
            else:
                q.put((seq, snapshot, None))

        threading.Thread(target=worker, daemon=True).start()
        try: self._wallet_job = self.after(100, self._poll_wallet)
        except tk.TclError:
            self._wallet_inflight = False
            self._wallet_started = None

    def _poll_wallet(self):
        self._wallet_job = None
        try:
            seq, snapshot, error = self._wallet_queue_ref().get_nowait()
        except queue.Empty:
            started = getattr(self, "_wallet_started", None)
            if started is not None and time.monotonic() - started > WALLET_REQUEST_TIMEOUT_S:
                # A thread pode continuar presa na rede; o resultado atrasado é
                # descartado pelo número de sequência. O importante é não ficar
                # para sempre sem confirmação de payout.
                self._wallet_inflight = False
                self._wallet_started = None
                _log("[wallet] tempo esgotado na consulta; nova tentativa no próximo ciclo")
                self._on_wallet_error("tempo esgotado na consulta à Wallet")
                return
            try: self._wallet_job = self.after(100, self._poll_wallet)
            except tk.TclError: pass
            return
        if seq != getattr(self, "_wallet_seq", 0):
            # Resultado de uma requisição abandonada pelo watchdog: descarta,
            # mas continua esperando a requisição atual (senão a confirmação
            # do payout ficaria sem quem a buscasse na fila).
            if getattr(self, "_wallet_inflight", False):
                try: self._wallet_job = self.after(100, self._poll_wallet)
                except tk.TclError: pass
            return
        self._wallet_inflight = False
        self._wallet_started = None
        if error:
            self._wallet_error = error
            _log(f"[wallet] erro: {error[:160]}")
            self._on_wallet_error(error)
        else:
            self._wallet_failures = 0
            self._wallet_error = None
            self._on_wallet_snapshot(snapshot)
        if getattr(self, "_wallet_pending", False):
            self._wallet_pending = False
            self._request_wallet(force=True)

    def _on_wallet_snapshot(self, snapshot):
        self._wallet_data_at = snapshot.get("data_at")
        self._wallet_refresh_at = snapshot.get("refresh_at")
        last = snapshot.get("last")
        cycle = snapshot.get("cycle_seconds")
        if cycle in (TOTAL_SECONDS, IRREGULAR_SECONDS):
            self._wallet_cycle = cycle
        if last is None:
            if self._phase() == WAIT_PAYOUT:
                self._update_status("aguardando payout na Wallet…", TEMA["fg_hint"])
            return
        seen = getattr(self, "_wallet_last", None)
        if seen is not None and last <= seen:
            if self._phase() == WAIT_PAYOUT:
                self._update_status("payout ainda não registrado · aguardando…",
                                    TEMA["fg_hint"])
            return
        confirmed, reason = self._wallet_value_matches(
            last, snapshot.get("previous"), snapshot.get("last_amount"))
        # Tanto a confirmação quanto a rejeição impedem reprocessar o mesmo ID/timestamp.
        self._wallet_last = last
        if not confirmed:
            _log(f"[wallet] payout {last:%H:%M:%S} não confirmado: {reason}")
            self._update_status(f"⚠ Wallet: {reason} · ciclo mantido", TEMA["fg_warn"])
            return
        if (self._phase() == ACTIVE and self._anchor_utc is not None
                and self._anchor_utc > last):
            # Payout mais antigo que o ciclo atual: não reancora, mas confere a
            # fase — o cache do ESI pode entregar o dado com ~1 h de atraso.
            self._sync_phase_from_wallet(last)
            return  # ciclo atual já é posterior a este payout
        self._apply_wallet_payout(last)

    def _wallet_value_matches(self, payout_ts, previous, credit):
        """Compara crédito ESI com 54% dos bounties em ``(previous, payout]``."""
        if previous is None or credit is None or not self.log_path:
            return False, "base insuficiente"
        try:
            credit = Decimal(str(credit))
        except (InvalidOperation, TypeError, ValueError):
            return False, "base insuficiente"
        if not credit.is_finite() or credit <= 0 or previous >= payout_ts:
            return False, "base insuficiente"
        gross = bounty_gross_between(self.log_path, previous, payout_ts)
        if not gross:
            return False, "base insuficiente"
        expected = Decimal(gross) * PAYOUT_NET_RATE
        delta = abs(credit - expected) / expected
        _log(f"[wallet] valor payout={payout_ts:%H:%M:%S} "
             f"esperado={expected:.2f} observado={credit:.2f} "
             f"delta={delta * 100:.4f}%")
        if delta > WALLET_VALUE_TOLERANCE:
            return False, f"valor diverge {delta * 100:.4f}%"
        return True, f"valor confere ({delta * 100:.4f}%)"

    def _sync_phase_from_wallet(self, payout_ts):
        """Tenta alinhar o cronômetro com a fase calculada a partir do payout.

        A âncora é a primeira kill após o payout (regra do ciclo ESS). Se a
        projeção bater com o cronômetro dentro de ``WALLET_SYNC_TOLERANCE_S``,
        aplica o ajuste fino; se divergir mais que isso (pausa, ciclo de 15 min
        ou ESI muito atrasado), mantém o relógio e só registra.
        """
        if not self.log_path or not self.running or self._deadline is None:
            return
        anchor = first_bounty_after(self.log_path, payout_ts)
        if anchor is None:
            return
        now_eve, _, _ = _sane_now_eve(self.log_path)
        elapsed = (now_eve - anchor).total_seconds()
        if elapsed < 0:
            return
        cycle = self._cycle_seconds or TOTAL_SECONDS
        expected = cycle - (elapsed % cycle)
        current = self._deadline - time.monotonic()
        delta = expected - current
        _log(f"[sync] wallet: payout={payout_ts:%H:%M:%S} "
             f"ancora={anchor:%H:%M:%S} esperado={expected:.0f}s "
             f"atual={current:.0f}s delta={delta:+.1f}s")
        if abs(delta) > WALLET_SYNC_TOLERANCE_S:
            # Só avisa: o relógio NÃO é movido (o ESI pode entregar o payout com >1 h
            # de atraso). O aviso fica visível até Reload, parada ou nova âncora.
            self._wallet_phase_divergence_s = delta
            self._wallet_payout_ts = payout_ts
            _log(f"[sync] AVISO: fase deslocada {delta:+.0f}s pela Wallet "
                 f"(payout {payout_ts:%H:%M:%S})")
            self._update_status(
                f"⚠ Wallet diverge {delta:+.0f}s (fase deslocada) · cronômetro mantido; "
                "use Reload logo após o próximo payout", TEMA["fg_warn"])
            return
        self._clear_wallet_phase_warning("fase dentro da tolerância")
        self._latest_anchor_source = "wallet"
        self._update_confidence_indicator()
        if abs(delta) < 1.0:
            self._update_status("✓ fase conferida pela Wallet", TEMA["fg_sync"])
            self._persist_cycle_state()
            return
        self._deadline += delta
        self.remaining = max(1, math.ceil(self._deadline - time.monotonic()))
        self.alert_done = self.remaining <= ALERT_AT
        self._update_status(f"✓ ajuste de {delta:+.1f}s pela Wallet",
                            TEMA["fg_sync"])
        self._render(); self._schedule(); self._persist_cycle_state()

    def _apply_wallet_payout(self, payout_ts):
        """Payout confirmado: nova âncora = primeira kill após ele."""
        self._clear_wallet_phase_warning("nova âncora pela Wallet")
        anchor = self._anchor_utc
        if (self._latest_anchor_source == "payout-received"
                and self._phase() == ACTIVE and anchor is not None
                and abs((payout_ts - anchor).total_seconds()) <= DECLARED_PAYOUT_TOLERANCE_S):
            # O usuário já declarou este payout com Reload e o ciclo está ancorado
            # nele: só confirma o selo, sem mover o cronômetro para trás.
            self._latest_anchor_source = "wallet"
            self._cancel_payout_retry()
            _log(f"[cycle] Wallet confirma o Reload de {anchor:%H:%M:%S} "
                 f"(payout {payout_ts:%H:%M:%S})")
            self._update_status(
                f"✓ payout confirmado · EVE {payout_ts:%H:%M:%S}", TEMA["fg_sync"])
            self._update_confidence_indicator(); self._persist_cycle_state()
            return
        now_eve, _, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        first = None
        if self.log_path:
            first = first_bounty_after(self.log_path, payout_ts)
        pending = getattr(self, "_pending_kill", None)
        if first is None and pending is not None and pending > payout_ts:
            first = pending
        self._pending_kill = None
        self._record_payout(payout_ts, "wallet")
        self._cancel_payout_retry()
        if first is None:
            _log(f"[cycle] IDLE após payout {payout_ts:%H:%M:%S}; sem kill nova")
            self._reset_idle("✓ payout confirmado · aguardando primeira kill",
                             TEMA["fg_sync"])
            return
        self._update_status(
            f"✓ payout EVE {payout_ts:%H:%M:%S} · nova kill {first:%H:%M:%S}",
            TEMA["fg_sync"])
        _log(f"[cycle] payout confirmado {payout_ts:%H:%M:%S}; "
             f"nova âncora {first:%H:%M:%S}")
        self._start_cycle_from_kill(first, source="wallet", now_eve=now_eve)

    def _on_wallet_error(self, error):
        self._wallet_failures = getattr(self, "_wallet_failures", 0) + 1
        _log(f"[wallet] indisponível: {str(error)[:160]}")
        if self._phase() == WAIT_PAYOUT:
            self._update_status("Wallet indisponível · tentando novamente…",
                                TEMA["fg_alerta"])
        elif self._phase() == IDLE:
            self._update_status("aguardando primeira kill · Wallet indisponível",
                                TEMA["fg_hint"])

    def _schedule_payout_retry(self):
        if getattr(self, "_payout_job", None) is not None: return
        try: self._payout_job = self.after(20000, self._payout_retry)
        except tk.TclError: pass

    def _cancel_payout_retry(self):
        job = getattr(self, "_payout_job", None)
        if job is not None:
            try: self.after_cancel(job)
            except tk.TclError: pass
            self._payout_job = None

    def _payout_retry(self):
        self._payout_job = None
        if self._phase() != WAIT_PAYOUT: return
        started = getattr(self, "_wallet_retry_started", None)
        elapsed = (time.monotonic() - started) if started is not None else 0.0
        if elapsed > WAIT_GRACE_S:
            # Tempo máximo esperando confirmação: não ficar preso no 00:00.
            if getattr(self, "_wallet_error", None):
                self._wallet_fallback()
            else:
                self._reset_idle("payout não registrado · aguardando primeira kill",
                                 TEMA["fg_alerta"])
            return
        self._request_wallet(force=True)
        self._schedule_payout_retry()

    def _wallet_fallback(self):
        """ESI fora do ar após o prazo: continua só se a sessão estiver ativa."""
        if not self._recent_activity():
            _log("[cycle] fallback: sem atividade recente; aguardando primeira kill")
            self._reset_idle("payout não confirmado · aguardando primeira kill",
                             TEMA["fg_alerta"])
            return
        cycle = self._wallet_cycle or TOTAL_SECONDS
        self._cancel_payout_retry()
        self._set_phase(ACTIVE)
        self._latest_anchor_source = "log-watch"
        self._cycle_seconds = cycle
        self.remaining = cycle
        self.alert_done = False
        self._deadline = time.monotonic() + cycle
        self.running = True
        self._paused_left = None
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._update_status("⚠ payout não confirmado · ciclo estimado de 20 min",
                            TEMA["accent_alert"])
        _log("[cycle] fallback estimado: Wallet indisponível")
        self._render(); self._update_confidence_indicator(); self._schedule()
        self._persist_cycle_state()

    def _start_wallet_poll(self):
        if not self._wallet_enabled(): return
        if getattr(self, "_wallet_poll_job", None) is not None: return
        try: self._wallet_poll_job = self.after(60000, self._wallet_poll)
        except tk.TclError: pass

    def _stop_wallet_poll(self):
        job = getattr(self, "_wallet_poll_job", None)
        if job is not None:
            try: self.after_cancel(job)
            except tk.TclError: pass
            self._wallet_poll_job = None

    def _wallet_poll(self):
        self._wallet_poll_job = None
        if not self._wallet_enabled(): return
        phase = self._phase()
        near = phase == WAIT_PAYOUT
        if phase == ACTIVE and self._deadline is not None:
            near = (self._deadline - time.monotonic()) <= WALLET_POLL_NEAR_WINDOW_S
        if phase in (ACTIVE, WAIT_PAYOUT):
            self._request_wallet(force=True)
        if getattr(self, "_wallet_failures", 0) >= 3:
            delay = WALLET_POLL_FAIL_S
        elif near:
            delay = WALLET_POLL_NEAR_S
        elif phase == ACTIVE:
            delay = WALLET_POLL_ACTIVE_S
        else:
            delay = WALLET_POLL_IDLE_S
        try: self._wallet_poll_job = self.after(delay * 1000, self._wallet_poll)
        except tk.TclError: pass

    def _sync_wallet_now(self):
        if not self._wallet_enabled():
            self._update_status("Wallet ESI não configurada para este personagem",
                                TEMA["fg_hint"])
            return
        self._update_status("consultando Wallet…", TEMA["fg_hint"])
        self._request_wallet(force=True)

    # ------------------------------------------------------------ persistence
    def _state_target(self):
        """Arquivo de estado deste personagem (um por personagem)."""
        return state_path(self.char_name)

    def _legacy_state_target(self):
        """Arquivo global usado pela 8.0/8.1.0, lido apenas para migrar."""
        return state_path(None)

    def _persist_cycle_state(self):
        """Salva prazo/fase em UTC para retomar após reiniciar."""
        target = self._state_target()
        try:
            phase = self._phase()
            if (phase == IDLE and self._first_anchor is None
                    and not self.running and self._paused_left is None):
                clear_state(target); return
            if not (self.running or self._paused_left is not None
                    or self._first_anchor is not None):
                clear_state(target); return
            now_ref = (_sane_now_eve(self.log_path)[0] if self.log_path
                       else _utc_now_corrected())
            deadline_utc = None
            if self.running and self._deadline is not None:
                deadline_utc = now_ref + timedelta(
                    seconds=self._deadline - time.monotonic())
            save_state(build_state(
                saved_at=now_ref,
                anchor=self._first_anchor,
                source=self._latest_anchor_source,
                cycle_seconds=self._cycle_seconds,
                running=bool(self.running),
                deadline_utc=deadline_utc,
                paused_left=self._paused_left,
                phase=phase,
                wallet_last=getattr(self, "_wallet_last", None),
                wallet_cycle=getattr(self, "_wallet_cycle", TOTAL_SECONDS),
                char=self.char_name,
            ), target)
        except Exception as exc:
            _log(f"[state] falha ao salvar: {exc}")

    def _restore_cycle(self):
        """Retoma se o app fechou há pouco; senão estima pelo Gamelog.

        Fechado há muito tempo e sem ratting agora: abre parado, esperando a
        primeira kill. Nunca inventa payout.
        """
        target = self._state_target()
        legacy_target = self._legacy_state_target()
        if not _load_config().get("resume_cycle", True):
            clear_state(target)
            return False
        state = load_state(target)
        legacy_source = False
        if state is None and legacy_target != target:
            # Estado global gravado por uma versão anterior: migra uma vez.
            state = load_state(legacy_target)
            legacy_source = state is not None
        owns_state = state is not None
        if state is not None:
            state_char = (state.get("char") or "").lower()
            if state_char != (self.char_name or "").lower():
                # O ciclo salvo pertence a outro personagem (ou a um modo manual).
                state = None
                legacy_source = False
                owns_state = False
        if state is not None:
            self._wallet_last = state.get("wallet_last") or getattr(self, "_wallet_last", None)
            self._wallet_cycle = state.get("wallet_cycle") or self._predicted_cycle()
            phase = state.get("phase") or ACTIVE
            if phase == WAIT_PAYOUT:
                if self._mode() != "log_wallet":
                    # O modo legado não consulta a Wallet: restaurar uma
                    # confirmação pendente deixaria o cronômetro parado em 00:00.
                    clear_state(target)
                    if legacy_source: clear_state(legacy_target)
                    return False
                now_eve, _, _ = _sane_now_eve(self.log_path)
                saved_at = state.get("saved_at")
                if (saved_at is not None
                        and (now_eve - saved_at).total_seconds() > WAIT_GRACE_S):
                    clear_state(target); return False
                cycle = valid_cycle(state["cycle_seconds"])
                self._set_phase(WAIT_PAYOUT)
                self._first_anchor = state["anchor"]; self._anchor_utc = state["anchor"]
                self._latest_anchor_source = "wallet-wait"
                self._cycle_seconds = cycle
                self.running = False; self._deadline = None; self._paused_left = None
                self.remaining = 0; self.alert_done = True
                self._update_status("prazo vencido · confirmando payout…",
                                    TEMA["accent_alert"])
                self._render(); self._update_confidence_indicator()
                self._wallet_retry_started = time.monotonic()
                self._request_wallet(force=True)
                self._schedule_payout_retry()
                self._persist_cycle_state()
                if legacy_source: clear_state(legacy_target)
                return True

        now_eve, _, _ = _sane_now_eve(self.log_path)
        run = read_recent_bounty_run(self.log_path) if self.log_path else []
        last_payout = (state.get("wallet_last") if state is not None
                       else getattr(self, "_wallet_last", None))
        origin, phase, deadline_utc, anchor = startup_plan(
            state, now_eve, run, last_payout)
        if origin == "parado":
            if owns_state:
                clear_state(target)
                if legacy_source: clear_state(legacy_target)
            self._set_phase(IDLE)
            self._first_anchor = None; self._anchor_utc = None
            self._latest_anchor_source = None
            self.running = False; self._deadline = None; self._paused_left = None
            self.remaining = TOTAL_SECONDS
            return False

        self._set_phase(phase)
        self._first_anchor = self._anchor_utc = anchor
        left = (deadline_utc - now_eve).total_seconds()
        if origin == "gamelog":
            cycle = TOTAL_SECONDS
            self.running = True; self._paused_left = None
            self._deadline = time.monotonic() + left
            self._latest_anchor_source = "gamelog-estimate"
        else:
            cycle = valid_cycle(state["cycle_seconds"])
            self.running = bool(state.get("running"))
            self._latest_anchor_source = "resume"
            if self.running:
                saved_deadline = state.get("deadline_utc")
                if saved_deadline is not None and saved_deadline <= now_eve:
                    # Ciclos vencidos voltam ao passo de 20 min.
                    cycle = TOTAL_SECONDS
                self._paused_left = None
                self._deadline = time.monotonic() + left
            else:
                self._paused_left = float(state["paused_left"])
                self._deadline = None
        self._cycle_seconds = cycle
        self.remaining = max(1, math.ceil(left))
        self.alert_done = self.remaining <= ALERT_AT
        label = format_remaining(self.remaining)
        if origin == "gamelog":
            if self.start_btn is not None:
                self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            self._update_status(f"ciclo estimado pelo gamelog · {label}",
                                TEMA["fg_warn"])
        elif self.running:
            if self.start_btn is not None:
                self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            self._update_status(f"ciclo retomado · {label}", TEMA["fg_sync"])
        else:
            self._update_status(f"pausa retomada · {label}", TEMA["fg_hint"])
        self._render(); self._update_confidence_indicator()
        if self.running: self._schedule()
        _log(f"[state] {origin} left={left:.1f}s cycle={self._cycle_seconds} "
             f"running={self.running} phase={self._phase()}")
        if origin == "gamelog" or legacy_source:
            self._persist_cycle_state()
        if legacy_source:
            # Persiste no arquivo do personagem antes de descartar o global.
            clear_state(legacy_target)
        return True

    # ------------------------------------------------------------- confidence
    def _confidence_details(self):
        if not self.sync_info:
            base = "Modo manual: nenhuma validação de payout pelos Gamelogs."
        elif self._confidence_state is None:
            self._update_confidence_indicator()
            base = self._confidence_state[1] if self._confidence_state else "Sem informação de sincronização."
        else:
            base = self._confidence_state[1] if self._confidence_state else "Sem informação de sincronização."
        diag = getattr(self, "_clock_diag", None)
        wallet = wallet_age_line(getattr(self, "_wallet_data_at", None),
                                 getattr(self, "_wallet_refresh_at", None))
        parts = [part for part in (base, diag, wallet) if part]
        return "\n".join(parts)

    def _update_confidence_indicator(self):
        if not self.sync_info: return
        # Qualquer sinal de atividade serve: combate com NPC (log-off timer) ou
        # bounty. Sem nenhum dos dois, conta desde que o watcher começou.
        marks = [mark for mark in (getattr(self, "_last_combat_mono", None),
                                   self._last_bounty_mono)
                 if mark is not None]
        observed_from = max(marks) if marks else self._watch_since_mono
        idle = max(0.0, time.monotonic() - observed_from)
        state = _assess_sync_confidence(
            self._latest_anchor_source, self._first_anchor is not None,
            idle_seconds=idle, log_available=self._log_observation_ok)
        changed = (state[0] != (self._confidence_state or (None,))[0])
        self._confidence_state = state
        if self.confidence_label is not None:
            try:
                self.confidence_label.config(text=state[0], fg=TEMA[state[2]])
            except tk.TclError: pass
        if changed:
            _log(f"[confidence] {state[0]}: {state[1]}")
            if state[0] in ("INCERTO", "SEM LOG"):
                self._update_status("⚠ " + state[0].lower() + " · aguarde bounty ou confirme Reload", TEMA[state[2]])
