"""EVE Timer: ui.widgets."""

from datetime import datetime, timedelta, timezone
import tkinter as tk
from evetimer.config.theme import TEMA
from evetimer.core.metrics import _fmt_isk
from evetimer.core.timekeeping import _resolve_eve_payout_time, _utc_now, parse_eve_time
from evetimer.services.clock import _sane_now_eve


def _compact_number(value):
    value = float(value or 0)
    for scale, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= scale:
            return f"{value / scale:.2f} {suffix}"
    return f"{value:,.0f}".replace(",", ".")


class _DashboardTooltip:
    """Tooltip owned by its widget; never leaves windows or timers behind."""
    def __init__(self, widget, text):
        self.widget, self.text, self.popup, self.job = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, event=None):
        self.hide()
        self.job = self.widget.after(450, self.show)

    def show(self):
        self.job = None
        if not self.widget.winfo_exists(): return
        text = self.text() if callable(self.text) else self.text
        if not text: return
        self.popup = tk.Toplevel(self.widget)
        self.popup.overrideredirect(True)
        self.popup.attributes("-topmost", True)
        x, y = self.widget.winfo_pointerxy()
        self.popup.geometry(f"+{min(x + 12, self.widget.winfo_screenwidth() - 350)}+{min(y + 18, self.widget.winfo_screenheight() - 110)}")
        tk.Label(self.popup, text=text, bg="#243449", fg="#edf4fc",
                 font=("Segoe UI", 9), padx=12, pady=8,
                 wraplength=320, justify="left").pack()

    def hide(self, event=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.popup:
            self.popup.destroy()
            self.popup = None


class _StatCard(tk.Frame):
    def __init__(self, parent, title, color=None):
        color = color or TEMA["fg_normal"]
        super().__init__(parent, bg=TEMA["card_bg"])
        tk.Frame(self, bg=color, height=3).pack(fill="x")
        self._title = tk.Label(self, text=title, font=("Segoe UI", 9, "bold"),
                               fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w")
        self._title.pack(fill="x", padx=10, pady=(8, 0))
        self._value = tk.Label(self, text="—", font=("Segoe UI", 22, "bold"),
                               fg=color, bg=TEMA["card_bg"], anchor="w")
        self._value.pack(fill="x", padx=10)
        self._sub = tk.Label(self, text="", font=("Segoe UI", 7),
                             fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w")
        self._sub.pack(fill="x", padx=10, pady=(0, 8))

    def set(self, value, sub=""):
        self._value.config(text=str(value))
        self._sub.config(text=sub)


class _BarChart(tk.Frame):
    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        if title:
            tk.Label(self, text=title, font=("Segoe UI", 9, "bold"),
                     fg=TEMA["fg_text"], bg=TEMA["bg"],
                     anchor="w").pack(fill="x", pady=(0, 4))
        self.canvas = tk.Canvas(self, bg=TEMA["card_bg"],
                                highlightthickness=0, bd=0, height=40)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self._items = []
        self._hover_text = ""
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)
        self.canvas.bind("<Motion>", self._hover)

    def _hover(self, event):
        index = int((event.y - 4) // 36)
        value = ""
        if 0 <= index < len(self._items):
            label, amount, _ = self._items[index]
            value = f"{label}: {_fmt_isk(amount)}"
        if value != self._hover_text:
            self._hover_text = value
            self._tip.schedule()

    def set_data(self, items):
        self._items = list(items or [])
        self._redraw()

    def _redraw(self):
        c = self.canvas; c.delete("all")
        w = c.winfo_width()
        if w < 100 or not self._items:
            c.config(height=56)
            c.create_text(max(10, w // 2), 28, text="Sem dados no período", fill=TEMA["fg_hint"], font=("Segoe UI", 9))
            return
        h_per = 36
        label_w = min(140, max(80, w // 4))
        bar_max = max(1, w - label_w - 110)
        max_val = max((v for _, v, _ in self._items), default=1) or 1
        for i, (label, value, color) in enumerate(self._items):
            y = i * h_per + 4
            c.create_text(label_w - 8, y + h_per // 2, text=label,
                          anchor="e", fill="#e6edf3", font=("Segoe UI", 8))
            bw = max(2, int((value / max_val) * bar_max) if bar_max > 0 else 0)
            c.create_rectangle(label_w, y + 4,
                               label_w + bw, y + h_per - 4,
                               fill=color, outline="")
            c.create_text(label_w + bw + 6, y + h_per // 2,
                          text=_compact_number(value), anchor="w",
                          fill="#8b949e", font=("Consolas", 8))
        c.config(height=len(self._items) * h_per + 8)


class _HeatmapChart(tk.Frame):
    """Heatmap estilo GitHub: linhas = personagens, colunas = tempo.

    Cada célula colorida = 1 bucket de tempo com N entradas de bounty.
    A cor indica a intensidade (densidade de kills naquele bucket)."""

    # escala de 5 níveis (verde → verde claro)
    _COLORS = ["#0e4429", "#006d32", "#26a641", "#39d353", "#7ee787"]
    _EMPTY = "#21262d"   # cinza muito escuro para células vazias (visível mas sutil)

    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        header = tk.Frame(self, bg=TEMA["bg"])
        header.pack(fill="x", pady=(0, 4))
        if title:
            tk.Label(header, text=title, font=("Segoe UI", 9, "bold"),
                     fg=TEMA["fg_text"], bg=TEMA["bg"],
                     anchor="w").pack(side="left")

        legend = tk.Frame(header, bg=TEMA["bg"])
        legend.pack(side="right")
        tk.Label(legend, text="Menos", font=("Segoe UI", 7),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(0, 4))
        for color in self._COLORS:
            sw = tk.Frame(legend, bg=color, width=10, height=10,
                          highlightthickness=0, bd=0)
            sw.pack(side="left", padx=1)
            sw.pack_propagate(False)
        tk.Label(legend, text="Mais", font=("Segoe UI", 7),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(4, 0))

        self.canvas = tk.Canvas(self, bg=TEMA["card_bg"],
                                highlightthickness=0, bd=0, height=40)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self._stats = []
        self._start = None
        self._end = None
        self._cells = {}
        self._hover_text = ""
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)
        self.canvas.bind("<Motion>", self._hover)

    def _hover(self, event):
        items = self.canvas.find_overlapping(event.x, event.y, event.x, event.y)
        text = next((self._cells[i] for i in items if i in self._cells), "")
        if text != self._hover_text:
            self._hover_text = text
            self._tip.schedule()

    def set_data(self, stats_list, start, end):
        self._stats = list(stats_list or [])
        self._start = start
        self._end = end
        self._redraw()

    def _redraw(self):
        c = self.canvas; c.delete("all")
        if not self._stats or not self._start or not self._end:
            c.config(height=40); return
        w = c.winfo_width()
        if w < 100: return
        duration = (self._end - self._start).total_seconds()
        if duration <= 0:
            c.config(height=40); return

        # layout horizontal
        self._cells.clear()
        row_h = 22
        gap = 3
        label_w = min(140, max(80, w // 5))
        chart_w = w - label_w - 8
        target_bw = 7  # ~7px de pitch por célula = visual compacto
        num_buckets = max(10, min(150, int(chart_w / target_bw)))
        bucket_s = max(60, int(duration / num_buckets))
        num_buckets = int(duration / bucket_s) + 1
        bw = chart_w / max(1, num_buckets)

        # 1ª passada: matriz de contagens e máximo global
        matrix = []
        global_max = 0
        for s in self._stats:
            counts = [0] * num_buckets
            for ts in s.get("bounty_timestamps", []):
                if ts < self._start or ts > self._end:
                    continue
                idx = int((ts - self._start).total_seconds() / bucket_s)
                if 0 <= idx < num_buckets:
                    counts[idx] += 1
            matrix.append(counts)
            if counts:
                m = max(counts)
                if m > global_max:
                    global_max = m

        # desenho
        for i, s in enumerate(self._stats):
            name = (s.get("name") or "?")[:18]
            y = i * (row_h + gap) + 26
            c.create_text(label_w - 6, y + row_h // 2, text=name,
                          anchor="e", fill="#e6edf3", font=("Segoe UI", 8))

            counts = matrix[i]
            for j, cnt in enumerate(counts):
                x1 = label_w + j * bw
                x2 = x1 + max(1, bw - 1)
                if cnt == 0:
                    color = self._EMPTY
                else:
                    # 5 níveis proporcionais ao máximo global
                    level = min(5, 1 + int((cnt / max(1, global_max)) * 4))
                    color = self._COLORS[level - 1]
                cell = c.create_rectangle(x1, y, x2, y + row_h, fill=color, outline="")
                begin = self._start + timedelta(seconds=j * bucket_s)
                finish = min(self._end, begin + timedelta(seconds=bucket_s))
                self._cells[cell] = f"{s.get('name', '?')}\n{begin:%d/%m %H:%M:%S} – {finish:%H:%M:%S} UTC\n{cnt} entradas de bounty"

        for fraction in (0, 0.5, 1):
            stamp = self._start + timedelta(seconds=duration * fraction)
            c.create_text(label_w + fraction * chart_w, 12, text=stamp.strftime("%d/%m %H:%M"), anchor="w" if fraction == 0 else "e" if fraction == 1 else "center", fill=TEMA["fg_hint"], font=("Segoe UI", 8))
        c.config(height=len(self._stats) * (row_h + gap) + 34)


def _bind_drag(widget, root):
    def start(e): widget._dx, widget._dy = e.x, e.y
    def move(e):
        x = root.winfo_x() + (e.x - widget._dx)
        y = root.winfo_y() + (e.y - widget._dy)
        root.geometry(f"+{x}+{y}")
    widget.bind("<Button-1>", start)
    widget.bind("<B1-Motion>", move)


def _human_ago(dt):
    if not dt: return "inativa"
    diff = (_utc_now() - dt).total_seconds()
    if diff < 0: return "futuro?"
    if diff < 60: return f"há {int(diff)}s"
    if diff < 3600: return f"há {int(diff // 60)}m"
    return f"há {int(diff // 3600)}h"


def _make_close_btn(parent, bg, on_close, small=False):
    s = 8 if small else 9
    c = tk.Label(parent, text="✕", font=("Segoe UI", s, "bold"),
                 fg=TEMA["fg_hint"], bg=bg, cursor="hand2",
                 padx=6 if small else 8, pady=2)
    c.pack(side="right")
    c.bind("<Button-1>", lambda _e: on_close())
    c.bind("<Enter>", lambda _e: c.config(fg=TEMA["btn_danger"]))
    c.bind("<Leave>", lambda _e: c.config(fg=TEMA["fg_hint"]))
    return c


def _make_gear_btn(parent, bg, on_click, small=False):
    s = 8 if small else 9
    g = tk.Label(parent, text="⚙", font=("Segoe UI", s),
                 fg=TEMA["fg_hint"], bg=bg, cursor="hand2", padx=4, pady=2)
    g.pack(side="right")
    g.bind("<Button-1>", on_click)
    g.bind("<Enter>", lambda _e: g.config(fg=TEMA["fg_text"]))
    g.bind("<Leave>", lambda _e: g.config(fg=TEMA["fg_hint"]))
    return g


class EveTimeDialog(tk.Toplevel):
    def __init__(self, parent, on_ok, header=None, action_label="Sincronizar",
                 reference_now=None):
        super().__init__(parent)
        self.on_ok = on_ok
        self.reference_now = reference_now
        self.title("EVE Timer · horário EVE")
        self.configure(bg=TEMA["bg"])
        self.resizable(False, False)
        self.attributes("-topmost", True)
        parent.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_x(), parent.winfo_y()
        w, h = 300, 180
        self.geometry(f"{w}x{h}+{px + (pw - w) // 2}+{py + (ph - h) // 2}")
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(body, text=header or "Último payout — horário EVE (UTC)",
                 font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg"]).pack(anchor="w")
        tk.Label(body, text="Ex: 16:55 · 16:55:30 · 2024.11.08 16:55:00",
                 font=("Segoe UI", 7), fg=TEMA["fg_hint"],
                 bg=TEMA["bg"]).pack(anchor="w", pady=(2, 8))
        self.entry = tk.Entry(body, font=("Consolas", 14),
                              bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                              insertbackground=TEMA["fg_text"],
                              relief="flat", justify="center")
        self.entry.pack(fill="x", ipady=6)
        self.entry.insert(0, (self.reference_now or _utc_now()).strftime("%H:%M:%S"))
        self.entry.focus_set(); self.entry.select_range(0, "end")
        self.entry.bind("<Return>", lambda _e: self._confirm())
        self.error = tk.Label(body, text="", font=("Segoe UI", 7),
                              fg=TEMA["fg_error"], bg=TEMA["bg"])
        self.error.pack(anchor="w", pady=(4, 0))
        btns = tk.Frame(body, bg=TEMA["bg"]); btns.pack(fill="x", pady=(8, 0))
        tk.Button(btns, text="Cancelar", command=self.destroy,
                  bg=TEMA["btn_reset"], fg="#ffffff",
                  activebackground=TEMA["btn_reset_h"], activeforeground="#ffffff",
                  relief="flat", bd=0, font=("Segoe UI", 9),
                  padx=14, pady=4, cursor="hand2").pack(side="right", padx=(4, 0))
        tk.Button(btns, text=action_label, command=self._confirm,
                  bg=TEMA["btn_sync"], fg="#ffffff",
                  activebackground=TEMA["btn_sync_h"], activeforeground="#ffffff",
                  relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                  padx=14, pady=4, cursor="hand2").pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set(); self.lift(); self.focus_force()

    def _confirm(self):
        raw = self.entry.get().strip()
        if self.reference_now is not None:
            # F11: horário UTC usado apenas como âncora de sincronização.
            # Reobtém o relógio ao confirmar (o diálogo pode ficar aberto).
            now_eve = _sane_now_eve(self.reference_log_path)[0] if getattr(
                self, "reference_log_path", None) else _utc_now()
            try:
                ts = _resolve_eve_payout_time(raw, now_eve)
            except ValueError as exc:
                self.error.config(text=str(exc)); return
        else:
            ts = parse_eve_time(raw)
            if ts is None:
                self.error.config(text="Formato inválido."); return
        self.destroy(); self.on_ok(ts)


class _ScrollFrame(tk.Frame):
    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = tk.Scrollbar(self, orient="vertical", width=8,
                               command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfig(self._win, width=e.width))
        for w in (self.canvas, self.inner):
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
            w.bind("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))
    def _on_wheel(self, e):
        delta = -1 if e.delta > 0 else 1
        self.canvas.yview_scroll(delta, "units")



class _TimelineChart(tk.Frame):
    """Série temporal de valores registrados no Gamelog, sem inferir payouts."""
    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        tk.Label(self, text=title, bg=TEMA["bg"], fg=TEMA["fg_text"],
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        self.subtitle = tk.Label(self, text="Sem dados no período", bg=TEMA["bg"],
                                 fg=TEMA["fg_hint"], font=("Segoe UI", 8), anchor="w")
        self.subtitle.pack(fill="x", pady=(0, 5))
        self.canvas = tk.Canvas(self, bg=TEMA["card_bg"], height=206,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Motion>", self._hover)
        self._bins = []
        self._start = self._end = None
        self._bin_seconds = 0
        self._hover_text = ""
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)

    def set_data(self, stats_list, start, end):
        self._start, self._end = start, end
        self._bins, self._bin_seconds = [], 0
        if start is not None and end is not None:
            duration = (end - start).total_seconds()
            if duration > 0:
                # Até 48 buckets, evitando criar milhares de objetos Canvas.
                import math
                options = (60, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400)
                self._bin_seconds = next((x for x in options if duration / x <= 48),
                                         max(86400, math.ceil(duration / 48 / 86400) * 86400))
                count = min(49, int(duration / self._bin_seconds) + 1)
                values = [0] * count
                for member in stats_list:
                    for moment, amount in member.get("bounty_isk_per_minute", {}).items():
                        idx = int((moment - start).total_seconds() // self._bin_seconds)
                        if 0 <= idx < count:
                            values[idx] += amount
                self._bins = values
        self.subtitle.config(text=(
            f"ISK registrado por intervalo • {self._bin_seconds // 60} min por coluna • UTC"
            if self._bins else "Nenhum bounty no período selecionado"))
        self._redraw()

    def _hover(self, event):
        if not self._bins:
            return
        c = self.canvas
        width = max(1, c.winfo_width() - 64)
        index = int((event.x - 48) / width * len(self._bins))
        index = max(0, min(len(self._bins) - 1, index))
        from_dt = self._start + timedelta(seconds=index * self._bin_seconds)
        to_dt = min(self._end, from_dt + timedelta(seconds=self._bin_seconds))
        value = (f"{from_dt:%d/%m %H:%M} – {to_dt:%H:%M} UTC\n"
                 f"ISK registrado: {_fmt_isk(self._bins[index])}")
        if value != self._hover_text:
            self._hover_text = value
            self._tip.schedule()

    def _redraw(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), 206
        c.configure(height=h)
        if w < 110:
            return
        if not self._bins:
            c.create_text(w / 2, h / 2, text="Sem eventos de bounty",
                          fill=TEMA["fg_hint"], font=("Segoe UI", 9))
            return
        left, right, top, bottom = 48, w - 16, 18, h - 33
        plot_w, plot_h = max(1, right - left), max(1, bottom - top)
        peak = max(1, max(self._bins))
        for fraction in (0, 0.5, 1):
            y = bottom - fraction * plot_h
            c.create_line(left, y, right, y, fill=TEMA["progress_glow"])
            c.create_text(left - 5, y, text=_compact_number(peak * fraction),
                          anchor="e", fill=TEMA["fg_hint"], font=("Consolas", 7))
        n = len(self._bins)
        cell = plot_w / n
        for idx, value in enumerate(self._bins):
            x0 = left + idx * cell + 1
            x1 = max(x0 + 1, left + (idx + 1) * cell - 1)
            y = bottom - (value / peak) * plot_h
            c.create_rectangle(x0, y, x1, bottom, fill=TEMA["fg_live"],
                               outline="", width=0)
        for fraction in (0, 0.5, 1):
            t = self._start + timedelta(seconds=(self._end - self._start).total_seconds() * fraction)
            x = left + plot_w * fraction
            c.create_text(x, h - 16, text=t.strftime("%d/%m %H:%M"),
                          anchor="w" if fraction == 0 else "e" if fraction == 1 else "center",
                          fill=TEMA["fg_hint"], font=("Segoe UI", 7))
