"""EVE Timer: ui.timer."""

import math
import time
import tkinter as tk
from evetimer.services.alerts import beep
from evetimer.config.constants import TOTAL_SECONDS, WIN_TIMER_COMPACT_H, WIN_TIMER_COMPACT_W, WIN_TIMER_H, WIN_TIMER_ULTRA_H, WIN_TIMER_ULTRA_W, WIN_TIMER_W
from evetimer.config.storage import _load_config, _save_config
from evetimer.config.theme import TEMA
from evetimer.core.timekeeping import _utc_now
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.clock import _estimate_now, _sane_now_eve
from evetimer.services.platform import apply_round_corners
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.ui.dashboard import show_dashboard_dialog
from evetimer.ui.theme import _timer_color
from evetimer.ui.widgets import EveTimeDialog, _DashboardTooltip, _bind_drag, _make_close_btn, _make_gear_btn


class TimerFrame(TimerSyncMixin, TimerCycleMixin, tk.Frame):
    def __init__(self, root, app, sync):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.sync_info = sync
        self.char_name = sync["name"] if sync else None
        self.log_path = sync["path"] if sync else None
        self.remaining = TOTAL_SECONDS; self.running = False; self.alert_done = False
        self._first_anchor = None; self._latest_anchor_source = None
        self._deadline = None; self._paused_left = None
        self._job = None; self._flash_job = None; self._diag_job = None
        self._watch_job = None; self._watch_offset = 0; self._watch_buffer = b""
        self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_interval_ms = 3000
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self.confidence_label = None
        cfg = _load_config()
        self.visual_mode = cfg.get("visual_mode", "full")
        if self.visual_mode not in ("full", "compact", "ultra"): self.visual_mode = "full"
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
        root.bind("<F6>",  lambda _e: self._new_cycle_payout())
        root.bind("<F7>",  lambda _e: self._open_payout_dialog())
        root.bind("<F8>",  lambda _e: self.start())
        root.bind("<F9>",  lambda _e: self.toggle())
        root.bind("<F11>", lambda _e: self._open_time_dialog())
        root.bind("<F12>", lambda _e: self._register_irregular_payout())
        root.bind("<Escape>", lambda _e: root.destroy())
        if self.sync_info:
            # Automatic start is deliberately armed only for NEW bounty lines.
            # Historic log/payout/burst timestamps must not move the clock.
            self._update_status("aguardando primeiro bounty · F11 manual", TEMA["fg_hint"])
            self._start_log_watch()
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
            delta = (_estimate_now(self.log_path) - _utc_now()).total_seconds()
            if abs(delta) >= 5:
                cor = TEMA["fg_alerta"] if abs(delta) < 60 else TEMA["btn_danger"]
                self.status_label.config(text=f"⚠ Δ {delta:+.0f}s · log vs PC", fg=cor)
        except tk.TclError: return
        except Exception: pass
        self._diag_job = self.after(3000, self._update_time_diag)

    def _open_time_dialog(self):
        if not self.sync_info: return
        self._refresh_log_path()
        now_eve, _, _ = _sane_now_eve(self.log_path)
        dialog = EveTimeDialog(
            self.master, self._on_time_input,
            header="F11 — Último payout (referência UTC)",
            action_label="Sincronizar ciclo", reference_now=now_eve)
        dialog.reference_log_path = self.log_path

    def _open_payout_dialog(self):
        EveTimeDialog(self.master, self._on_register_payout,
                      header="Registrar payout — horário EVE (UTC)",
                      action_label="Registrar e sincronizar")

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
        self.start_btn = None; self.time_btn = None
        self.irregular_btn = None; self.now_btn = None
        if self.visual_mode == "compact": self._build_compact()
        elif self.visual_mode == "ultra": self._build_ultra()
        else: self._build_full()
        try: self.master.geometry(f"+{pos[0]}+{pos[1]}")
        except tk.TclError: pass
        if self.start_btn is not None:
            if self.running: self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            else: self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._render()
        self._update_confidence_indicator()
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
        body.pack(fill="both", expand=True, padx=(4, 4), pady=(0, 1))
        self.label = tk.Label(body, text="20:00", font=("Consolas", 16, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(side="left", padx=(2, 4))
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self.label.bind("<Button-3>", self._show_menu)
        self._create_control_buttons(body, 6, 0, 1)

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

    def _initial_status_text(self):
        if self.sync_info:
            if self._first_anchor is None: return "informe payout (🕒)"
            if self._latest_anchor_source == "payout-burst": return "⚠ burst"
            if self._latest_anchor_source == "manual-reference": return "F11 · sincronizado"
            return "sincronizado"
        return "correndo" if self.running else "pronto"

    def _initial_status_color(self):
        if self.sync_info:
            if self._first_anchor is None: return TEMA["fg_hint"]
            if self._latest_anchor_source == "payout-burst": return TEMA["accent_alert"]
            return TEMA["fg_live"]
        return TEMA["fg_live"] if self.running else TEMA["fg_hint"]

    def _create_control_buttons(self, parent, fs, padx_b, btn_padx=4):
        self.start_btn = self._mk_btn(parent, "▶", self.toggle,
                                      TEMA["btn_start"], TEMA["btn_start_h"], fs, 2, btn_padx)
        self.start_btn.pack(side="left", padx=padx_b)
        if self.sync_info:
            self.time_btn = self._mk_btn(parent, "🕒", self._open_time_dialog,
                                         TEMA["btn_sync"], TEMA["btn_sync_h"],
                                         max(7, fs - 1), 2, btn_padx)
            self.time_btn.pack(side="left", padx=padx_b)
            self.now_btn = self._mk_btn(parent, "ISK", self._new_cycle_payout,
                                        TEMA["btn_reset"], TEMA["btn_reset_h"],
                                        max(7, fs - 2), 3, btn_padx)
            self.now_btn.pack(side="left", padx=padx_b)
        else:
            self.time_btn = None; self.now_btn = None
        self.irregular_btn = self._mk_btn(parent, "15m", self._register_irregular_payout,
                                          TEMA["btn_reset"], TEMA["btn_reset_h"],
                                          max(7, fs - 2), 3, btn_padx)
        self.irregular_btn.pack(side="left", padx=padx_b)

    def _build_buttons(self, compact=False):
        bf = tk.Frame(self, bg=TEMA["bg"])
        bf.pack(fill="x", pady=(4, 8 if compact else 12))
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
        m.add_command(label="  ▶ Iniciar / ⏸ Pausar (F9)", command=self.toggle)
        m.add_command(label="  ⏱  Novo ciclo / Payout recebido (F6)", command=self._new_cycle_payout)
        m.add_command(label="  📝 Registrar payout (F7)", command=self._open_payout_dialog)
        m.add_command(label="  📊 Dashboard do log (F4)", command=self._open_dashboard)
        m.add_command(label="  ⚠ Payout irregular 15min (F12)",
                      command=self._register_irregular_payout)
        if self.sync_info:
            m.add_separator()
            m.add_command(label="  🔍 Detectar pelo log", command=self._detect_from_log)
            m.add_command(label="  🕒 F11 · Sincronizar pelo payout", command=self._open_time_dialog)
        m.add_separator()
        m.add_command(label="  ◀ Voltar ao menu", command=self._back)
        try: m.tk_popup(event.x_root, event.y_root)
        finally: m.grab_release()

    def _set_visual(self, mode):
        if mode not in ("full", "compact", "ultra") or mode == self.visual_mode: return
        self.visual_mode = mode
        cfg = _load_config(); cfg["visual_mode"] = mode; _save_config(cfg)
        self._build_ui()

    def destroy(self):
        self._stop_log_watch()
        for j in (self._flash_job, self._job, self._diag_job):
            if j is not None:
                try: self.after_cancel(j)
                except tk.TclError: pass
        for seq in ("<F4>", "<F6>", "<F7>", "<F8>", "<F9>",
                    "<F11>", "<F12>", "<Escape>"):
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

    def _restyle(self, b, text, bg, hbg):
        b._normal_bg, b._hover_bg = bg, hbg
        b.config(text=text, bg=bg, activebackground=hbg)

    def _render(self):
        if self.label is None: return
        m, s = divmod(self.remaining, 60)
        color = _timer_color(self.remaining)
        try: self.label.config(text=f"{m:02d}:{s:02d}", fg=color)
        except tk.TclError: return
        if self.progress is not None:
            try:
                w = self.progress.winfo_width()
                if w > 1:
                    pct = max(0.0, min(1.0, self.remaining / TOTAL_SECONDS))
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

    def _update_status(self, text, color=None):
        if self.status_label is not None:
            try: self.status_label.config(text=text, fg=color or TEMA["fg_status"])
            except tk.TclError: pass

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
        else:
            ds = max(1, math.ceil(sl))
            d = max(1, min(1000, math.ceil((sl - (ds - 1)) * 1000)))
        self._job = self.after(d, self._tick)


    def _beep(self, count):
        beep(count)

    def _set_running_style(self, running):
        if running:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        else:
            self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
