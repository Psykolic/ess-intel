"""EVE Timer: ui.timer."""

import math
import queue
import threading
import time
import tkinter as tk
from evetimer.services.alerts import beep
from evetimer.config.constants import TOTAL_SECONDS, WIN_TIMER_COMPACT_H, WIN_TIMER_COMPACT_W, WIN_TIMER_H, WIN_TIMER_ULTRA_H, WIN_TIMER_ULTRA_W, WIN_TIMER_W
from evetimer.log import _log
from evetimer.config.storage import _load_config, update_config
from evetimer.config.theme import TEMA, TEMA_CLARO, tema
from evetimer.core.cycle import IDLE
from evetimer.core.timer import TimerCycleMixin, format_remaining
from evetimer.services.clock import _estimate_now, _utc_now_corrected
from evetimer.services.clock_sync import measure_esi_clock_offset
from evetimer.services.intel_bridge import IntelMonitor, format_intel_line, read_bridge
from evetimer.platform import apply_round_corners
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.ui.dashboard import show_dashboard_dialog
from evetimer.ui.theme import _timer_color
from evetimer.ui.widgets import _DashboardTooltip, _bind_drag, _make_close_btn, _make_gear_btn


def _wallet_phase_suffix(owner):
    """Marca curta e persistente quando a Wallet indica fase deslocada.

    Função de módulo (e não método) para funcionar com qualquer objeto que
    empreste os métodos de status do ``TimerFrame``.
    """
    div = getattr(owner, "_wallet_phase_divergence_s", None)
    return "" if div is None else f" · ⚠ fase deslocada {div:+.0f}s"


# Botao Reload: so o icone no botao (feedback dos testers 8.2.5, #85); o tooltip explica quando usar.
RELOAD_ICON = "🔄"
RELOAD_TIP = ("Reload: clique assim que o aviso de payout aparecer no jogo para ajustar o cronômetro. "
              "O primeiro ciclo pode ter 2 a 3 min de diferença; o ESI não serve para isso, pois atrasa.")
INTEL_POLL_MS = 3000


class TimerFrame(TimerSyncMixin, TimerCycleMixin, tk.Frame):
    def __init__(self, root, app, sync):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.sync_info = sync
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
        self.confidence_label = None
        self._intel_label = None
        self._intel_text = ""
        self._intel_level = "nada"
        self._intel_visible = False
        self._intel_compact = False
        self._intel_base_size = (WIN_TIMER_W, WIN_TIMER_H)
        self._intel_before = None
        self._intel_job = None
        self._intel_queue = queue.Queue()
        self._intel_inflight = False
        self._intel_monitor = IntelMonitor()
        cfg = _load_config()
        self._intel_beep = bool(cfg.get("intel_bridge_beep", False))
        self.visual_mode = cfg.get("visual_mode", "full")
        if self.visual_mode not in ("full", "compact", "ultra"): self.visual_mode = "full"
        self._cycle_mode = cfg.get("cycle_mode", "log_wallet")
        if self._cycle_mode not in ("log_wallet", "legacy"):
            self._cycle_mode = "log_wallet"
        tema_salvo = cfg.get("theme")
        if tema(tema_salvo) is TEMA_CLARO:
            TEMA.clear()
            TEMA.update(TEMA_CLARO)
        self._visual_var = tk.StringVar(value=self.visual_mode)
        self.live_label = None; self.title_label = None; self.label = None
        self.confidence_label = None
        self.progress = None; self.progress_bg_rect = None; self.progress_rect = None
        self.status_pill = None; self.status_label = None
        self.start_btn = None; self.time_btn = None
        self.irregular_btn = None; self.now_btn = None
        self.pack(fill="both", expand=True)
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        self._build_ui()
        root.bind("<F4>",  lambda _e: self._open_dashboard())
        root.bind("<F8>",  lambda _e: self.start())
        root.bind("<F9>",  lambda _e: self.toggle())
        root.bind("<Escape>", lambda _e: root.destroy())
        restored = self._restore_cycle()
        if self.sync_info:
            # Automatic start is deliberately armed only for NEW bounty lines.
            # Historic log/payout/burst timestamps must not move the clock.
            if not restored:
                hint = ("aguardando primeira kill · Wallet confirma o payout"
                        if self._cycle_mode == "log_wallet"
                        else "aguardando primeiro bounty novo · Reload reinicia")
                self._update_status(hint, TEMA["fg_hint"])
            self._start_log_watch()
            if self._cycle_mode == "log_wallet":
                self._request_wallet(force=True)
                self._start_wallet_poll()
        self._start_intel_watch()
        self._state_job = self.after(15000, self._save_state_tick)
        self.after(80, lambda: apply_round_corners(root, 12))
        self.after(100, root.lift)
        if self.sync_info and self.log_path:
            self._start_time_diag()

    def _start_time_diag(self): self._update_time_diag()

    def _update_time_diag(self):
        if self._diag_job is not None:
            try: self.after_cancel(self._diag_job)
            except tk.TclError: pass
            self._diag_job = None
        if not self.sync_info or not self.log_path or self.status_label is None: return
        mode = _load_config().get('time_source', 'auto')
        if mode == 'pc':
            self._diag_job = self.after(3000, self._update_time_diag); return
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
                    cor = TEMA["fg_alerta"] if abs(delta) < 60 else TEMA["btn_danger"]
                    self._paint_status(f"⚠ {self._clock_diag}", cor)
            elif self._diag_pill:
                self._diag_pill = False
                self._paint_status(self._status_text, self._status_color)
        except tk.TclError: return
        except Exception: pass
        self._diag_job = self.after(3000, self._update_time_diag)

    def _open_dashboard(self):
        if not self.log_path: return
        show_dashboard_dialog(self.master, self.log_path, self.char_name)

    def _build_ui(self):
        try: pos = (self.master.winfo_x(), self.master.winfo_y())
        except tk.TclError: pos = (40, 40)
        for child in self.winfo_children(): child.destroy()
        self.live_label = None; self.title_label = None; self.label = None
        self.confidence_label = None
        self.progress = None; self.progress_bg_rect = None; self.progress_rect = None
        self.status_pill = None; self.status_label = None
        self._intel_label = None; self._intel_before = None
        self.start_btn = None; self.time_btn = None
        self.irregular_btn = None; self.now_btn = None
        if self.visual_mode == "compact": self._build_compact()
        elif self.visual_mode == "ultra": self._build_ultra()
        else: self._build_full()
        try: self.master.geometry(f"+{pos[0]}+{pos[1]}")
        except tk.TclError: pass
        self._apply_intel_layout(force=True)
        if self.start_btn is not None:
            if self.running: self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            else: self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._render()
        self._update_confidence_indicator()
        if getattr(self, "_status_text", None):
            # Trocar de visual reconstrói os widgets: devolve o último status
            # em vez de voltar ao texto genérico inicial.
            self._update_status(self._status_text, getattr(self, "_status_color", None))
        self.after(60, lambda: apply_round_corners(self.master, 12))

    def _build_header(self, height):
        header = tk.Frame(self, bg=TEMA["bg_header"], height=height)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        _bind_drag(header, self.master); return header

    def _build_accent_line(self):
        c = TEMA["accent_rating"] if self.sync_info else TEMA["accent_ratando"]
        tk.Frame(self, bg=c, height=2).pack(fill="x")

    def _build_full(self):
        self.master.geometry(f"{WIN_TIMER_W}x{WIN_TIMER_H}+40+40")
        header = self._build_header(24)
        title = (f"🎯 {self.char_name[:13]}…" if self.char_name and len(self.char_name) > 14
                 else f"🎯 {self.char_name}" if self.char_name else "⏱   MANUAL")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 9, "bold"),
                                    fg=TEMA["fg_text"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(12, 4))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 11),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left", padx=(2, 0))
        self._build_confidence_badge(header, compact=False)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy())
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu)
        self._build_accent_line()
        self.label = tk.Label(self, text="20:00", font=("Consolas", 32, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(expand=True, fill="both")
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self._build_progress_bar(3, 14)
        if self.sync_info: self._build_status_pill()
        self._build_intel_line()
        self._build_buttons(False)

    def _build_compact(self):
        self.master.geometry(f"{WIN_TIMER_COMPACT_W}x{WIN_TIMER_COMPACT_H}+40+40")
        header = self._build_header(18)
        title = (self.char_name[:8] + "…" if self.char_name and len(self.char_name) > 9
                 else self.char_name if self.char_name else "⏱")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 7, "bold"),
                                    fg=TEMA["fg_hint"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(8, 2))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 9),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left")
        self._build_confidence_badge(header, compact=True)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy(), True)
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu, True)
        self._build_accent_line()
        self.label = tk.Label(self, text="20:00", font=("Consolas", 20, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(expand=True, fill="both")
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self._build_progress_bar(2, 10)
        self._build_status_pill(True)
        self._build_intel_line(compact=True)
        self._build_buttons(True)

    def _build_ultra(self):
        self.master.geometry(f"{WIN_TIMER_ULTRA_W}x{WIN_TIMER_ULTRA_H}+40+40")
        header = self._build_header(16)
        title = (self.char_name[:9] + "…" if self.char_name and len(self.char_name) > 10
                 else self.char_name if self.char_name else "⏱")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 7, "bold"),
                                    fg=TEMA["fg_hint"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(6, 1))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 8),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left", padx=(1, 0))
        self._build_confidence_badge(header, compact=True)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy(), True)
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu, True)
        self._build_accent_line()
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=(5, 5), pady=(0, 1))

        # Esquerda: iniciar/parar.
        self.start_btn = self._mk_btn(
            body, "▶", self.toggle, TEMA["btn_start"], TEMA["btn_start_h"],
            6, 2, 1)
        self.start_btn.pack(side="left", padx=(0, 3))

        # Direita: Reload.
        right = tk.Frame(body, bg=TEMA["bg"])
        right.pack(side="right")
        self.time_btn = None
        if self.sync_info:
            self.now_btn = self._mk_reload_btn(right, 8, 3, 1)
            self.now_btn.pack(side="left", padx=(0, 2))
        else:
            self.now_btn = None

        # Centro: cronômetro realmente centralizado na janela.
        self.label = tk.Label(body, text="20:00", font=("Consolas", 16, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"],
                              anchor="center")
        self.label.place(relx=0.5, rely=0.5, anchor="center")
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self.label.bind("<Button-3>", self._show_menu)
        # O modo ultra não tem pill de status: o tooltip do cronômetro é onde
        # o usuário lê "payout confirmado", calibração, burst etc.
        _DashboardTooltip(self.label, self._status_details)

    def _build_progress_bar(self, height, pad_x):
        wrapper = tk.Frame(self, bg=TEMA["bg"])
        wrapper.pack(fill="x", padx=pad_x, pady=(0, 6 if height == 3 else 4))
        self.progress = tk.Canvas(wrapper, height=height, bg=TEMA["progress_bg"],
                                  highlightthickness=0, bd=0)
        self.progress.pack(fill="x")
        self.progress_bg_rect = self.progress.create_rectangle(
            0, 0, 0, height, fill=TEMA["progress_glow"], outline="")
        self.progress_rect = self.progress.create_rectangle(
            0, 0, 0, height, fill=TEMA["fg_normal"], outline="")

    def _build_status_pill(self, compact=False):
        wrapper = tk.Frame(self, bg=TEMA["bg"]); wrapper.pack(fill="x", pady=(0, 4))
        self.status_pill = tk.Frame(wrapper, bg=TEMA["pill_bg"], highlightthickness=0, bd=0)
        self.status_pill.pack(padx=(10 if compact else 16), pady=1, fill="x")
        self.status_label = tk.Label(self.status_pill, text=self._initial_status_text(),
                                     font=("Segoe UI", 6 if compact else 7, "bold"),
                                     fg=self._initial_status_color(), bg=TEMA["pill_bg"],
                                     anchor="center", padx=10, pady=3)
        self.status_label.pack(fill="x")

    def _build_intel_line(self, compact=False):
        self._intel_compact = compact
        self._intel_base_size = ((WIN_TIMER_COMPACT_W, WIN_TIMER_COMPACT_H) if compact
                                 else (WIN_TIMER_W, WIN_TIMER_H))
        self._intel_label = tk.Label(
            self, text=getattr(self, "_intel_text", ""),
            font=("Segoe UI", 6 if compact else 7), bg=TEMA["bg"],
            fg=TEMA["fg_hint"], anchor="center")
        self._paint_intel()

    def _apply_intel_layout(self, force=False):
        """Empacota a linha e ajusta a altura só quando há texto.

        A janela do timer tem tamanho fixo; a linha do Intel só pode ocupar
        espaço quando tem algo para mostrar. Alternar ``nada`` <-> ``alerta``
        é o único momento em que o layout muda (evita piscar a cada leitura).
        """
        label = self._intel_label
        if label is None:
            self._intel_visible = False
            return
        want = getattr(self, "_intel_level", "nada") != "nada"
        if not force and want == self._intel_visible:
            return
        base_w, base_h = self._intel_base_size
        if want:
            if not label.winfo_manager():
                options = {"fill": "x",
                           "padx": 10 if self._intel_compact else 16,
                           "pady": (0, 3)}
                if self._intel_before is not None:
                    options["before"] = self._intel_before
                try: label.pack(**options)
                except tk.TclError: return
            self.update_idletasks()
            height = base_h + label.winfo_reqheight() + 3
        else:
            try: label.pack_forget()
            except tk.TclError: pass
            height = base_h
        self._intel_visible = want
        try:
            x, y = self.master.winfo_x(), self.master.winfo_y()
            self.master.geometry(f"{base_w}x{height}+{x}+{y}")
        except tk.TclError: pass

    def _start_intel_watch(self):
        self._stop_intel_watch()
        self._intel_poll()

    def _stop_intel_watch(self):
        if self._intel_job is not None:
            try: self.after_cancel(self._intel_job)
            except tk.TclError: pass
            self._intel_job = None

    def _intel_poll(self):
        self._intel_job = None
        if self._intel_inflight:
            self._intel_job = self.after(INTEL_POLL_MS, self._intel_poll)
            return
        self._intel_inflight = True
        q = self._intel_queue

        def worker():
            try: q.put(read_bridge())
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
        except tk.TclError: self._intel_job = None

    def _paint_intel(self):
        if self._intel_label is None: return
        level = getattr(self, "_intel_level", "nada")
        color = TEMA["fg_alerta"] if level == "alerta" else TEMA["fg_hint"]
        try:
            self._intel_label.config(text=getattr(self, "_intel_text", ""),
                                     fg=color)
        except tk.TclError: pass

    def _initial_status_text(self):
        # Mantém a marca de fase deslocada ao recriar o rótulo (troca de visual).
        return self._initial_status_base() + _wallet_phase_suffix(self)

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

    def _initial_status_color(self):
        if self.sync_info:
            if self._first_anchor is None: return TEMA["fg_hint"]
            if self._latest_anchor_source == "wallet": return TEMA["fg_live"]
            if self._latest_anchor_source == "wallet-wait": return TEMA["accent_alert"]
            if self._latest_anchor_source == "resume": return TEMA["fg_sync"]
            if self._latest_anchor_source == "rollover": return TEMA["fg_sync"]
            if self._latest_anchor_source == "payout-burst": return TEMA["accent_alert"]
            return TEMA["fg_live"]
        return TEMA["fg_live"] if self.running else TEMA["fg_hint"]

    def _create_control_buttons(self, parent, fs, padx_b, btn_padx=4):
        self.start_btn = self._mk_btn(parent, "▶", self.toggle,
                                      TEMA["btn_start"], TEMA["btn_start_h"], fs, 2, btn_padx)
        self.start_btn.pack(side="left", padx=padx_b)
        if self.sync_info:
            self.now_btn = self._mk_reload_btn(parent, fs, 3, btn_padx)
            self.now_btn.pack(side="left", padx=padx_b)
        else:
            self.time_btn = None; self.now_btn = None

    def _build_buttons(self, compact=False):
        bf = tk.Frame(self, bg=TEMA["bg"])
        bf.pack(fill="x", pady=(4, 8 if compact else 12))
        self._intel_before = bf
        inner = tk.Frame(bf, bg=TEMA["bg"]); inner.pack()
        self._create_control_buttons(inner, 10 if compact else 12, 3 if compact else 4)

    def _show_menu(self, event):
        m = tk.Menu(self, tearoff=0, bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                    activebackground=TEMA["btn_sync"], activeforeground="#ffffff",
                    bd=0, font=("Segoe UI", 9), activeborderwidth=0)
        m.add_radiobutton(label="  Visual: Padrão", variable=self._visual_var,
                          value="full", command=lambda: self._set_visual("full"))
        m.add_radiobutton(label="  Visual: Compacto", variable=self._visual_var,
                          value="compact", command=lambda: self._set_visual("compact"))
        m.add_radiobutton(label="  Visual: Ultra compacto", variable=self._visual_var,
                          value="ultra", command=lambda: self._set_visual("ultra"))
        m.add_separator()

        # Submenu Tema
        tema_var = tk.StringVar(value=_load_config().get("theme", "escuro"))
        m_tema = tk.Menu(m, tearoff=0)
        m_tema.add_radiobutton(label="  Escuro", variable=tema_var, value="escuro",
                               command=lambda: self._on_tema("escuro"))
        m_tema.add_radiobutton(label="  Claro", variable=tema_var, value="claro",
                               command=lambda: self._on_tema("claro"))
        m.add_cascade(label="  Tema", menu=m_tema)

        m.add_command(label="  ▶ Iniciar / ⏸ Pausar (F9)", command=self.toggle)
        m.add_command(label="  📊 Dashboard do log (F4)", command=self._open_dashboard)
        if self.sync_info:
            m.add_separator()
        m.add_command(label="  ⏱ Calibrar relógio (ESI)", command=self._calibrate_clock)
        m.add_command(label="  🔄 Sincronizar agora (Wallet)", command=self._sync_wallet_now)
        m.add_separator()
        m.add_command(label="  ◀ Voltar ao menu", command=self._back)

        try: m.tk_popup(event.x_root, event.y_root)
        finally: m.grab_release()

    def _set_visual(self, mode):
        if mode not in ("full", "compact", "ultra") or mode == self.visual_mode: return
        self.visual_mode = mode
        update_config(visual_mode=mode)
        self._build_ui()

    def _on_tema(self, tema_nome):
        update_config(theme=tema_nome)
        self._update_status("Tema aplicado ao reabrir o aplicativo.", TEMA["fg_status"])

    def destroy(self):
        self._stop_log_watch()
        self._stop_wallet_poll()
        self._stop_intel_watch()
        self._persist_cycle_state()
        for j in (self._flash_job, self._job, self._diag_job,
                  self._state_job, self._cal_job, self._wallet_job,
                  self._payout_job, self._wallet_poll_job):
            if j is not None:
                try: self.after_cancel(j)
                except tk.TclError: pass
        # Nenhum id pendurado: o smoke de GUI (tests/gui) verifica a invariante.
        self._flash_job = self._diag_job = self._state_job = None
        self._cal_job = self._wallet_job = self._payout_job = None
        for seq in ("<F4>", "<F8>", "<F9>", "<Escape>"):
            try: self.master.unbind(seq)
            except tk.TclError: pass
        super().destroy()

    def _back(self): self.app.show_start()

    def _mk_btn(self, parent, text, cmd, bg, hbg, font_size=12, width=2, padx=4):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hbg, activeforeground="#ffffff",
                      relief="flat", bd=0, highlightthickness=0,
                      font=("Segoe UI", font_size, "bold"),
                      width=width, padx=padx, pady=2, cursor="hand2", takefocus=0)
        b._normal_bg, b._hover_bg = bg, hbg
        b.bind("<Enter>", lambda _e: b.config(bg=b._hover_bg))
        b.bind("<Leave>", lambda _e: b.config(bg=b._normal_bg))
        return b

    def _mk_reload_btn(self, parent, font_size, width, padx):
        b = self._mk_btn(parent, RELOAD_ICON, self._reload_timer,
                         TEMA["btn_reset"], TEMA["btn_reset_h"], font_size, width, padx)
        _DashboardTooltip(b, RELOAD_TIP)
        return b

    def _restyle(self, b, text, bg, hbg):
        b._normal_bg, b._hover_bg = bg, hbg
        b.config(text=text, bg=bg, activebackground=hbg)

    def _render(self):
        if self.label is None: return
        exact = None
        if self.running and self._deadline is not None:
            exact = self._deadline - time.monotonic()
        tenths = exact is not None and 0 < exact <= 10
        shown = exact if tenths else self.remaining
        color = _timer_color(self.remaining)
        try: self.label.config(text=format_remaining(shown, tenths=tenths), fg=color)
        except tk.TclError: return
        if self.progress is not None:
            try:
                w = self.progress.winfo_width()
                if w > 1:
                    pct = max(0.0, min(1.0, self.remaining / self._cycle_seconds))
                    h = 2 if self.visual_mode == "compact" else 3
                    if self.progress_bg_rect is not None:
                        self.progress.coords(self.progress_bg_rect, 0, 0, w, h)
                        self.progress.itemconfig(self.progress_bg_rect,
                                                 fill=TEMA["progress_glow"])
                    self.progress.coords(self.progress_rect, 0, 0, int(w * pct), h)
                    self.progress.itemconfig(self.progress_rect, fill=color)
            except tk.TclError: pass

    def _build_confidence_badge(self, header, compact=False):
        if not self.sync_info: return
        self.confidence_label = tk.Label(
            header, text="AGUARDA", bg=TEMA["bg_header"], fg=TEMA["fg_hint"],
            font=("Segoe UI", 6 if compact else 7, "bold"), padx=3)
        self.confidence_label.pack(side="left", padx=(1, 0))
        _DashboardTooltip(self.confidence_label, self._confidence_details)
        _bind_drag(self.confidence_label, self.master)

    def _paint_status(self, text, color=None):
        suffix = _wallet_phase_suffix(self)
        # A mensagem do próprio aviso já traz "fase deslocada": não duplica.
        if suffix and text and "fase deslocada" not in text:
            text = f"{text}{suffix}"
        if self.status_label is not None:
            try: self.status_label.config(text=text, fg=color or TEMA["fg_status"])
            except tk.TclError: pass

    def _update_status(self, text, color=None):
        # Guardado mesmo sem pill (modo ultra): o tooltip do cronômetro mostra
        # o último status, que é a única saída de texto nesse modo.
        self._status_text = text
        self._status_color = color
        self._status_at = time.monotonic()
        self._diag_pill = False   # evento do ciclo tem prioridade sobre o Δ
        self._paint_status(text, color)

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

    def _flash(self, step=0):
        if self.label is None: return
        if self._flash_job is not None:
            try: self.after_cancel(self._flash_job)
            except tk.TclError: pass
            self._flash_job = None
        colors = [TEMA["fg_reset"], _timer_color(self.remaining)]
        try: self.label.config(fg=colors[step % 2])
        except tk.TclError: return
        if step < 3: self._flash_job = self.after(120, lambda: self._flash(step + 1))
        else: self._flash_job = None; self._render()

    def _cancel_job(self):
        if self._job is not None:
            try: self.after_cancel(self._job)
            except tk.TclError: pass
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
            self._state_job = self.after(15000, self._save_state_tick)
        except tk.TclError:
            pass

    def _calibrate_clock(self):
        if self._cal_job is not None: return
        self._update_status("calibrando relógio via ESI…", TEMA["fg_hint"])
        result = {}
        def worker():
            try: result["value"] = measure_esi_clock_offset()
            except Exception as exc: result["error"] = str(exc)
        threading.Thread(target=worker, daemon=True).start()
        def poll():
            if not result:
                try: self._cal_job = self.after(120, poll)
                except tk.TclError: self._cal_job = None
                return
            self._cal_job = None
            if "error" in result:
                _log(f"[clock] calibração falhou: {result['error']}")
                self._update_status("calibração indisponível · relógio do Gamelog mantido",
                                    TEMA["fg_alerta"])
                return
            offset, rtt = result["value"]
            # O cabeçalho Date tem resolução de 1 s: correções menores que 1 s
            # são ruído de medição e não devem piorar um PC já sincronizado.
            applied = offset if abs(offset) >= 1.0 else 0.0
            update_config(clock_offset_s=round(applied, 3))
            _log(f"[clock] offset={offset:+.3f}s aplicado={applied:+.3f}s "
                 f"rtt={rtt * 1000:.0f}ms")
            if applied:
                self._update_status(
                    f"relógio calibrado · Δ {offset:+.1f}s · RTT {rtt * 1000:.0f}ms",
                    TEMA["fg_sync"])
            else:
                self._update_status(
                    f"relógio já sincronizado · Δ {offset:+.2f}s (sem correção)",
                    TEMA["fg_live"])
        self._cal_job = self.after(120, poll)


    def _beep(self, count):
        beep(count)

    # --- protocolo de host do motor do ciclo (CycleHost) ------------------
    _host_errors = (tk.TclError,)

    def _status(self, text, role=None):
        self._update_status(text, TEMA.get(role, role) if role else None)

    def _host_alive(self):
        return self.winfo_exists()

    def _show_confidence(self, text, role):
        if self.confidence_label is None: return
        try: self.confidence_label.config(text=text, fg=TEMA[role])
        except tk.TclError: pass

    def _show_error(self, title, message):
        from tkinter import messagebox
        messagebox.showerror(title, message, parent=self.master)

    def _set_running_style(self, running):
        if self.start_btn is None: return
        if running:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        else:
            self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
