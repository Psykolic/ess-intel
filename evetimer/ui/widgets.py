"""EVE Timer: ui.widgets."""

from datetime import datetime, timedelta, timezone
import tkinter as tk
from evetimer.config.theme import TEMA
from evetimer.core.metrics import _fmt_isk
from evetimer.core.timekeeping import _utc_now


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
            for ts in s.get("bounty_timestamps") or ():
                if ts < self._start or ts > self._end:
                    continue
                idx = int((ts - self._start).total_seconds() / bucket_s)
                if 0 <= idx < num_buckets:
                    counts[idx] += 1
            # O histórico entrega buckets horários em vez de cada timestamp.
            for moment, kills in (s.get("hour_kills") or {}).items():
                idx = int((moment - self._start).total_seconds() / bucket_s)
                if 0 <= idx < num_buckets:
                    counts[idx] += kills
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
        if not hasattr(widget, "_dx") or not hasattr(widget, "_dy"):
            return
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



def _bin_label(seconds):
    """Rótulo humano para o tamanho de uma coluna do gráfico."""
    seconds = int(seconds or 0)
    if seconds >= 86400:
        days = seconds // 86400
        return f"{days} dia" + ("s" if days > 1 else "")
    if seconds >= 3600:
        hours = seconds // 3600
        return f"{hours} h"
    return f"{max(1, seconds // 60)} min"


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
        self._label = "ISK registrado"
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)

    def set_data(self, stats_list, start, end, factor=1.0):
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
                    for moment, amount in (member.get("bounty_isk_per_minute") or {}).items():
                        idx = int((moment - start).total_seconds() // self._bin_seconds)
                        if 0 <= idx < count:
                            values[idx] += amount
                    # Histórico: ISK agregado por hora em vez de por minuto.
                    for moment, amount in (member.get("hour_isk") or {}).items():
                        idx = int((moment - start).total_seconds() // self._bin_seconds)
                        if 0 <= idx < count:
                            values[idx] += amount
                self._bins = [v * factor for v in values]
        label = ("ISK recebido (líquido 54%)" if factor != 1.0 else "ISK registrado")
        self._label = label
        self.subtitle.config(text=(
            f"{label} por intervalo • {_bin_label(self._bin_seconds)} por coluna • UTC"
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
                 f"{self._label}: {_fmt_isk(self._bins[index])}")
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


class _MemberTable(tk.Frame):
    """Tabela unica por personagem: Personagem, Liquido, ISK/h, Eventos, Payout ESI."""

    HEADERS = ("Personagem", "Líquido", "ISK/h", "Eventos", "Payout ESI")

    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        if title:
            tk.Label(self, text=title, font=("Segoe UI", 9, "bold"), fg=TEMA["fg_text"],
                     bg=TEMA["bg"], anchor="w").pack(fill="x", pady=(0, 4))
        self.body = tk.Frame(self, bg=TEMA["card_bg"])
        self.body.pack(fill="x")
        self._tips = []
        self.set_data([], None)

    def set_data(self, rows, fleet):
        for widget in self.body.winfo_children():
            widget.destroy()
        self._tips = []
        self.body.columnconfigure(0, weight=1)
        for col, text in enumerate(self.HEADERS):
            tk.Label(self.body, text=text.upper(), font=("Segoe UI", 7, "bold"),
                     fg=TEMA["fg_hint"], bg=TEMA["card_bg"],
                     anchor="w" if col == 0 else "e").grid(row=0, column=col, sticky="ew",
                                                           padx=6, pady=(6, 2))
        if not rows:
            tk.Label(self.body, text="Sem dados no período", font=("Segoe UI", 9),
                     fg=TEMA["fg_hint"], bg=TEMA["card_bg"]).grid(row=1, column=0,
                                                                  columnspan=5, pady=10)
            return
        for index, row in enumerate(list(rows) + [fleet], 1):
            is_fleet = row is fleet
            font = ("Segoe UI", 8, "bold") if is_fleet else ("Segoe UI", 8)
            color = TEMA["fg_text"] if is_fleet else TEMA["fg_normal"]
            payout = "—" if row["payout"] is None else _compact_number(row["payout"])
            cells = (row["name"][:18], _compact_number(row["net"]),
                     _compact_number(row["per_hour"]), str(row["events"]), payout)
            for col, text in enumerate(cells):
                label = tk.Label(self.body, text=text, font=font, bg=TEMA["card_bg"],
                                 fg=TEMA["fg_warn"] if col == 4 else color,
                                 anchor="w" if col == 0 else "e")
                label.grid(row=index, column=col, sticky="ew", padx=6, pady=2)
                if col == 4 and row["payout"] is None:
                    self._tips.append(_DashboardTooltip(label, "Sem dados ESI"))
