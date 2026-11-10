"""EVE Timer: ui.navigation."""

import queue
import threading
import tkinter as tk
from evetimer.config.constants import WIN_PICK_H, WIN_PICK_W, WIN_START_H, WIN_START_W
from evetimer.config.theme import TEMA
from evetimer.services.gamelogs import scan_listeners
from evetimer.services.platform import apply_round_corners
from evetimer.ui.widgets import _ScrollFrame, _bind_drag, _human_ago, _make_close_btn


class StartFrame(tk.Frame):
    def __init__(self, root, app):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.pack(fill="both", expand=True)
        root.geometry(f"{WIN_START_W}x{WIN_START_H}+40+40")
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        header = tk.Frame(self, bg=TEMA["bg_header"], height=30)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        tf = tk.Frame(header, bg=TEMA["bg_header"]); tf.pack(side="left", padx=14)
        tk.Label(tf, text="⏱", font=("Segoe UI Emoji", 12),
                 fg=TEMA["fg_normal"], bg=TEMA["bg_header"]).pack(side="left")
        tk.Label(tf, text="  EVE TIMER", font=("Segoe UI", 10, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left")
        _make_close_btn(header, TEMA["bg_header"], root.destroy)
        tk.Frame(self, bg=TEMA["accent_rating"], height=2).pack(fill="x")
        _bind_drag(header, root)
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=16, pady=14)
        tk.Label(body, text="Escolha o modo", font=("Segoe UI", 8),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(anchor="w", pady=(0, 10))
        self._card(body, "▶", "Manual", "Timer de 20 min, sem sincronização",
                   TEMA["btn_start"], TEMA["btn_start_h"], lambda: app.show_timer(None))
        self._card(body, "🎯", "Automático", "Âncora no 1º payout ou horário EVE",
                   TEMA["btn_sync"], TEMA["btn_sync_h"], app.show_picker)
        self.after(50, lambda: apply_round_corners(root, 14))
    def _card(self, parent, icon, title, subtitle, bg, hover, cmd):
        card = tk.Frame(parent, bg=bg, cursor="hand2", height=54)
        card.pack(fill="x", pady=5); card.pack_propagate(False)
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="both", expand=True, padx=14, pady=10)
        tk.Label(inner, text=icon, font=("Segoe UI Emoji", 20),
                 bg=bg, fg="#ffffff", width=2).pack(side="left", padx=(0, 12))
        text = tk.Frame(inner, bg=bg); text.pack(side="left", fill="x", expand=True)
        tl = tk.Label(text, text=title, font=("Segoe UI", 11, "bold"),
                      bg=bg, fg="#ffffff", anchor="w"); tl.pack(fill="x")
        sl = tk.Label(text, text=subtitle, font=("Segoe UI", 7),
                      bg=bg, fg="#d0d7de", anchor="w"); sl.pack(fill="x")
        widgets = [card, inner, text, tl, sl]
        for w in widgets:
            w.bind("<Enter>", lambda _e: [x.config(bg=hover) for x in widgets])
            w.bind("<Leave>", lambda _e: [x.config(bg=bg) for x in widgets])
            w.bind("<Button-1>", lambda _e: cmd())


class PickerFrame(tk.Frame):
    def __init__(self, root, app):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.pack(fill="both", expand=True)
        root.geometry(f"{WIN_PICK_W}x{WIN_PICK_H}+40+40")
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        self._rows = []; self._selected = None; self._row_widgets = {}
        self._dead = False; self._gen = 0; self._loaded_gen = 0
        self._queue = queue.Queue(); self._poll_job = None; self._load_job = None
        header = tk.Frame(self, bg=TEMA["bg_header"], height=30)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        tf = tk.Frame(header, bg=TEMA["bg_header"]); tf.pack(side="left", padx=14)
        tk.Label(tf, text="🎯", font=("Segoe UI Emoji", 11),
                 fg=TEMA["accent_rating"], bg=TEMA["bg_header"]).pack(side="left")
        tk.Label(tf, text="  INÍCIO DO RATING", font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left")
        _make_close_btn(header, TEMA["bg_header"], app.show_start)
        tk.Frame(self, bg=TEMA["accent_rating"], height=2).pack(fill="x")
        _bind_drag(header, root)
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=14, pady=12)
        top = tk.Frame(body, bg=TEMA["bg"]); top.pack(fill="x")
        tk.Label(top, text="Personagens encontrados", font=("Segoe UI", 9),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left")
        refresh = tk.Label(top, text="↻", font=("Segoe UI", 12, "bold"),
                           fg=TEMA["fg_hint"], bg=TEMA["bg"], cursor="hand2", padx=6)
        refresh.pack(side="right")
        refresh.bind("<Button-1>", lambda _e: self._load())
        refresh.bind("<Enter>", lambda _e: refresh.config(fg=TEMA["fg_text"]))
        refresh.bind("<Leave>", lambda _e: refresh.config(fg=TEMA["fg_hint"]))
        self.scroll = _ScrollFrame(body, bg=TEMA["bg"])
        self.scroll.pack(fill="both", expand=True, pady=(8, 0))
        footer = tk.Frame(body, bg=TEMA["bg"])
        footer.pack(fill="x", pady=(10, 0))
        self.status = tk.Label(footer, text="lendo Gamelogs…", font=("Segoe UI", 8),
                               fg=TEMA["fg_status"], bg=TEMA["bg"], anchor="w")
        self.status.pack(fill="x", pady=(0, 8))
        btns = tk.Frame(footer, bg=TEMA["bg"]); btns.pack(fill="x")
        self._mk_btn(btns, "◀  Voltar", TEMA["btn_reset"], TEMA["btn_reset_h"],
                     app.show_start).pack(side="left")
        self.ok = self._mk_btn(btns, "▶  Iniciar", TEMA["btn_reset"],
                               TEMA["btn_reset_h"], self._confirm, bold=True)
        self.ok.pack(side="right")
        self._load_job = self.after(80, self._load)
        self.after(50, lambda: apply_round_corners(root, 14))
    def _mk_btn(self, parent, text, bg, hbg, cmd, bold=False):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hbg, activeforeground="#ffffff",
                      relief="flat", bd=0, highlightthickness=0,
                      font=("Segoe UI", 9, "bold" if bold else "normal"),
                      padx=16, pady=6, cursor="hand2")
        b._normal_bg, b._hover_bg = bg, hbg
        b.bind("<Enter>", lambda _e: b.config(bg=b._hover_bg))
        b.bind("<Leave>", lambda _e: b.config(bg=b._normal_bg))
        return b
    def _set_ok_active(self, active):
        if active:
            self.ok._normal_bg = TEMA["btn_sync"]; self.ok._hover_bg = TEMA["btn_sync_h"]
            self.ok.config(bg=TEMA["btn_sync"], fg="#ffffff")
        else:
            self.ok._normal_bg = TEMA["btn_reset"]; self.ok._hover_bg = TEMA["btn_reset_h"]
            self.ok.config(bg=TEMA["btn_reset"], fg=TEMA["fg_hint"])
    def _load(self):
        self._load_job = None
        if self._dead: return
        self._gen += 1; gen = self._gen
        self.status.config(text="lendo Gamelogs…", fg=TEMA["fg_status"])
        for w in self.scroll.inner.winfo_children(): w.destroy()
        self._rows = []; self._row_widgets = {}; self._selected = None
        self._set_ok_active(False)
        threading.Thread(target=self._load_worker, args=(gen,), daemon=True).start()
        if self._poll_job is None:
            self._poll_job = self.after(100, self._poll)
    def _load_worker(self, gen):
        try: data = scan_listeners()
        except Exception: data = []
        self._queue.put((gen, data))
    def _poll(self):
        self._poll_job = None
        if self._dead: return
        try:
            while True:
                gen, data = self._queue.get_nowait()
                if gen == self._gen:
                    self._loaded_gen = gen; self._on_loaded(data)
        except queue.Empty: pass
        if self._loaded_gen != self._gen:
            self._poll_job = self.after(100, self._poll)
    def _on_loaded(self, data):
        for w in self.scroll.inner.winfo_children(): w.destroy()
        self._row_widgets = {}; self._selected = None; self._rows = data
        if not data:
            self.status.config(text="Nenhum Gamelog encontrado.", fg=TEMA["fg_error"]); return
        for idx, item in enumerate(data): self._make_row(idx, item)
        self.status.config(text=f"{len(data)} personagem(ns) — clique para selecionar.",
                           fg=TEMA["fg_sync"])
    def _make_row(self, idx, item):
        row = tk.Frame(self.scroll.inner, bg=TEMA["card_bg"], cursor="hand2")
        row.pack(fill="x", pady=3)
        inner = tk.Frame(row, bg=TEMA["card_bg"])
        inner.pack(fill="x", padx=12, pady=10)
        avatar = tk.Canvas(inner, width=34, height=34, bg=TEMA["card_bg"],
                           highlightthickness=0, bd=0)
        avatar.pack(side="left", padx=(0, 12))
        avatar.create_oval(1, 1, 33, 33, fill=TEMA["accent_rating"], outline="", width=0)
        avatar.create_text(17, 17, text=(item["name"][0].upper() if item["name"] else "?"),
                           fill="#ffffff", font=("Segoe UI", 13, "bold"))
        text = tk.Frame(inner, bg=TEMA["card_bg"])
        text.pack(side="left", fill="x", expand=True)
        nl = tk.Label(text, text=item["name"], font=("Segoe UI", 10, "bold"),
                      bg=TEMA["card_bg"], fg=TEMA["fg_text"], anchor="w"); nl.pack(fill="x")
        anchor = item.get("anchor")
        st = f"Sessão ativa ({_human_ago(anchor)})" if anchor else "Sem sessão ativa no log"
        sl = tk.Label(text, text=st, font=("Segoe UI", 8),
                      bg=TEMA["card_bg"],
                      fg=TEMA["fg_live"] if anchor else TEMA["fg_hint"],
                      anchor="w"); sl.pack(fill="x")
        widgets = [row, inner, text, nl, sl]
        self._row_widgets[idx] = widgets
        def enter(_e, i=idx):
            if self._selected is not self._rows[i]:
                for w in widgets: w.config(bg=TEMA["card_hover"])
        def leave(_e, i=idx):
            if self._selected is not self._rows[i]:
                for w in widgets: w.config(bg=TEMA["card_bg"])
        def click(_e, i=idx): self._select(i)
        for w in widgets + [avatar]:
            w.bind("<Enter>", enter); w.bind("<Leave>", leave)
            w.bind("<Button-1>", click)
    def _select(self, idx):
        item = self._rows[idx]; self._selected = item
        for i, widgets in self._row_widgets.items():
            color = TEMA["card_sel"] if i == idx else TEMA["card_bg"]
            for w in widgets: w.config(bg=color)
        self._set_ok_active(True)
        self.status.config(text=f"Selecionado: {item['name']}", fg=TEMA["fg_live"])
    def _confirm(self):
        if not self._selected:
            self.status.config(text="Selecione um personagem primeiro.",
                               fg=TEMA["fg_error"]); return
        self.app.show_timer(self._selected)
    def destroy(self):
        self._dead = True
        for j in (self._poll_job, self._load_job):
            if j is not None:
                try: self.after_cancel(j)
                except tk.TclError: pass
        super().destroy()

