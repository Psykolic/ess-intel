"""Página Dashboard da janela principal (ESS-Intel 9.0, F3).

Só desenha: os números vêm de ``evetimer.services.dashboard_model`` (mesmos
helpers do dashboard Tk). A coleta roda numa thread; o resultado volta por uma
fila lida pela agenda Qt (``QtScheduleMixin``), com contador de geração para
descartar leituras antigas quando o período muda no meio.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from datetime import timedelta

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from evetimer.config.constants import WINDOW_OPTIONS
from evetimer.config.storage import update_config
from evetimer.services import dashboard_details as dd
from evetimer.services import dashboard_model as dm
from evetimer.services import history
from evetimer.services.activity_heatmap import heatmap_grid
from evetimer.services.dashboard_text import DETAIL_TABS
from evetimer.services.intel_bridge import format_intel_line, read_bridge
from evetimer.services.report import cycle_report

from . import palette as P
from .qt_host import QtScheduleMixin

POLL_MS = 80
CARD_TITLES = (("received", "Recebido líquido"), ("rate", "ISK por hora"),
               ("ess", "ESS acumulado"), ("wallet", "Payout confirmado (ESI)"))
COLUMNS = ("Personagem", "Líquido", "ISK/h", "Eventos", "Payout ESI")
EMPTY_TEXT = ("Nenhum personagem autorizado na ESI. A Fleet do dashboard usa só personagens "
              "autorizados (Wallet ESI): use o botão Contas ESI, no canto superior direito, "
              "para autorizar.")
EMPTY_TAB_TEXT = "Sem dados nesta aba."
EMPTY_HEATMAP_TEXT = "Sem atividade no periodo."
# Níveis 1..5 do heatmap: opacidade crescente de CONFIRMED sobre PANEL.
HEAT_LEVEL_ALPHA = (0.0, 0.25, 0.4, 0.55, 0.75, 1.0)
# Papel de cor do modelo -> atributo da paleta ativa (lido ao pintar).
DETAIL_ROLE_KEYS = {"text": "TEXT", "normal": "TITLE", "live": "CONFIRMED",
                    "sync": "SYNC_TEXT", "warn": "ESTIMATE", "orange": "CYCLE_TEXT",
                    "alert": "HOSTILE", "hint": "MUTED"}


def _detail_color(role: str | None) -> str:
    return getattr(P, DETAIL_ROLE_KEYS.get(role or "", "TEXT"))


def _qss_label(color: str, px: int | None = None, weight: int | None = None) -> str:
    parts = [f"color:{color}", "background:transparent"]
    if px:
        parts.append(f"font-size:{px}px")
    if weight:
        parts.append(f"font-weight:{weight}")
    return ";".join(parts)


class Card(QFrame):
    def __init__(self, title: str, value_color: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.setStyleSheet(f"#card{{background:{P.PANEL};border:1px solid {P.BORDER};"
                           "border-radius:10px}")
        self.setMinimumWidth(200)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(6)
        self.title = QLabel(title.upper())
        self.title.setFont(P.font(P.TEXT_FONT, 12, 600))
        self.title.setStyleSheet(_qss_label(P.MUTED))
        self.value = QLabel("—")
        self.value.setFont(P.font(P.MONO_FONT, 28, 700))
        self.value.setStyleSheet(_qss_label(value_color))
        self.sub = QLabel("")
        self.sub.setFont(P.font(P.TEXT_FONT, 12))
        self.sub.setStyleSheet(_qss_label(P.LABEL))
        self.sub.setWordWrap(True)
        for w in (self.title, self.value, self.sub):
            box.addWidget(w)

    def set(self, value: str, sub: str) -> None:
        self.value.setText(value)
        self.sub.setText(sub)


class CycleChart(QWidget):
    """Barras de ISK líquido por 20 min; a última (em andamento) em ciano."""

    def __init__(self) -> None:
        super().__init__()
        self.bins: list[tuple] = []
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_bins(self, bins: list[tuple]) -> None:
        self.bins = list(bins)
        self.setToolTip("\n".join(f"{start:%H:%M} UTC · {dm._compact_number(value)}"
                                  + (" (em andamento)" if live else "")
                                  for start, value, live in self.bins[-12:]))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        painter.setPen(QColor(P.BORDER))
        painter.drawLine(0, h - 1, w, h - 1)
        if not self.bins:
            painter.setPen(QColor(P.MUTED))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "sem dados no período")
            return
        top = max((v for _s, v, _l in self.bins), default=0) or 1
        n = len(self.bins)
        slot = w / n
        bar = max(2.0, slot * 0.7)
        painter.setPen(Qt.PenStyle.NoPen)
        for i, (_start, value, live) in enumerate(self.bins):
            height = (h - 8) * (value / top)
            color = QColor(P.SYNC if live else P.CYCLE)
            if live:
                color.setAlphaF(0.6)
            painter.setBrush(color)
            x = i * slot + (slot - bar) / 2
            painter.drawRoundedRect(QRectF(x, h - 1 - height, bar, height), 2, 2)


def _heat_color(level: int) -> QColor:
    """Cor da célula: vazia = TRACK; 1..5 = CONFIRMED com opacidade crescente."""
    if level <= 0:
        return QColor(P.TRACK)
    color = QColor(P.CONFIRMED)
    color.setAlphaF(HEAT_LEVEL_ALPHA[min(level, 5)])
    return color


class _HeatSwatch(QWidget):
    """Quadradinho da legenda "Menos ... Mais" (cor lida ao pintar)."""

    def __init__(self, level: int) -> None:
        super().__init__()
        self.level = level
        self.setFixedSize(10, 10)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(P.PANEL))
        painter.fillRect(self.rect(), _heat_color(self.level))


class ActivityHeatmap(QWidget):
    """Grade de atividade de bounty: linhas = personagens, colunas = buckets."""

    ROW_H = 22
    GAP = 3
    TOP = 26

    def __init__(self) -> None:
        super().__init__()
        self.grid: dict | None = None
        self._hover = ""
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(self._height(0))

    @staticmethod
    def cell_color(level: int) -> QColor:
        return _heat_color(level)

    @property
    def rows(self) -> list[dict]:
        return (self.grid or {}).get("rows") or []

    def set_grid(self, grid: dict | None) -> None:
        self.grid = grid
        self._hover = ""
        self.setToolTip("")
        rows = len(grid["rows"]) if grid else 0
        self.setFixedHeight(self._height(rows))
        self.update()

    def _height(self, rows: int) -> int:
        if not rows:
            return 48
        return rows * (self.ROW_H + self.GAP) + 34

    def visible_message(self) -> str:
        return "" if self.grid and self.grid.get("rows") else EMPTY_HEATMAP_TEXT

    def cell_tooltip(self, row: int, bucket: int) -> str:
        rows = (self.grid or {}).get("rows") or []
        if not (0 <= row < len(rows)):
            return ""
        counts = rows[row].get("counts") or []
        if not (0 <= bucket < len(counts)):
            return ""
        start = self.grid["start"]
        end = self.grid["end"]
        bucket_s = self.grid["bucket_s"]
        begin = start + timedelta(seconds=bucket * bucket_s)
        finish = min(end, begin + timedelta(seconds=bucket_s))
        name = rows[row].get("name") or "?"
        return (f"{name}\n{begin:%d/%m %H:%M:%S} – {finish:%H:%M:%S} UTC\n"
                f"{counts[bucket]} entradas de bounty")

    def _geometry(self) -> tuple[int, int, int, float] | None:
        rows = (self.grid or {}).get("rows") or []
        if not rows:
            return None
        w = self.width()
        label_w = min(140, max(80, w // 5))
        chart_w = max(1, w - label_w - 8)
        n = len(rows[0].get("counts") or [])
        return label_w, chart_w, n, chart_w / max(1, n)

    def _cell_at(self, x: float, y: float) -> tuple[int, int] | None:
        geo = self._geometry()
        if geo is None:
            return None
        label_w, _chart_w, n, bw = geo
        rows = self.grid["rows"]
        if x < label_w:
            return None
        row = int((y - self.TOP) / (self.ROW_H + self.GAP))
        col = int((x - label_w) / bw)
        if not (0 <= row < len(rows) and 0 <= col < n):
            return None
        top = self.TOP + row * (self.ROW_H + self.GAP)
        if not (top <= y <= top + self.ROW_H):
            return None
        return row, col

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        cell = self._cell_at(event.position().x(), event.position().y())
        text = self.cell_tooltip(*cell) if cell else ""
        if text != self._hover:
            self._hover = text
            self.setToolTip(text)
        super().mouseMoveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(P.PANEL))
        message = self.visible_message()
        if message:
            painter.setPen(QColor(P.LABEL))
            painter.setFont(P.font(P.TEXT_FONT, 12))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, message)
            return
        geo = self._geometry()
        if geo is None:
            return
        label_w, chart_w, n, bw = geo
        rows = self.grid["rows"]
        painter.setFont(P.font(P.TEXT_FONT, 10))
        painter.setPen(QColor(P.MUTED))
        for fraction, text in self.grid.get("ticks") or ():
            x = label_w + fraction * chart_w
            if fraction <= 0:
                rect = QRectF(x, 2, 120, 18)
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            elif fraction >= 1:
                rect = QRectF(x - 120, 2, 120, 18)
                align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            else:
                rect = QRectF(x - 60, 2, 120, 18)
                align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(rect, align, text)
        metrics = painter.fontMetrics()
        for i, row in enumerate(rows):
            y = self.TOP + i * (self.ROW_H + self.GAP)
            painter.setPen(QColor(P.TEXT))
            name = metrics.elidedText(str(row.get("name") or "?"),
                                      Qt.TextElideMode.ElideRight, max(10, label_w - 10))
            painter.drawText(QRectF(0, y, label_w - 6, self.ROW_H),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             name)
            levels = row.get("levels") or []
            painter.setPen(Qt.PenStyle.NoPen)
            for j in range(n):
                level = levels[j] if j < len(levels) else 0
                painter.setBrush(_heat_color(level))
                painter.drawRect(QRectF(label_w + j * bw, y, max(1.0, bw - 1), self.ROW_H))


class DashboardPage(QtScheduleMixin, QWidget):
    """Página Dashboard: período, cartões, tabela por personagem, barras e status."""

    chips_changed = Signal(dict)
    add_member_requested = Signal()

    def __init__(self, active_name: str | None = None, active_log: str | None = None,
                 hours: int | None = None,
                 collect: Callable[..., dict] | None = None,
                 parent: QWidget | None = None,
                 intel_source: Callable[[], tuple] | None = None) -> None:
        QWidget.__init__(self, parent)
        self._init_schedule()
        self.active_name, self.active_log = active_name, active_log
        self.hours = dm.saved_hours() if hours is None else hours
        self._collect = collect or dm.collect
        # F4b: com o intel no app a ponte vem em memória; None = arquivo-ponte.
        self._intel_source = intel_source
        self._queue: queue.Queue = queue.Queue()
        self._gen = 0
        self.loading = False
        self._pending = False
        self._progress: dict | None = None
        self._index = None
        self.last: dict | None = None
        self._last_raw: tuple | None = None
        self.detail_selection: int | None = None
        self._build()

    # --- construção -------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea{{background:{P.BG}}}")
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("body")
        body.setStyleSheet(f"#body{{background:{P.BG}}}")
        scroll.setWidget(body)
        box = QVBoxLayout(body)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(16)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("Sessão de ratting")
        title.setFont(P.font(P.TITLE_FONT, 26, 700))
        title.setStyleSheet(_qss_label(P.TITLE))
        self.subtitle = QLabel("")
        self.subtitle.setFont(P.font(P.TEXT_FONT, 14))
        self.subtitle.setStyleSheet(_qss_label(P.MUTED))
        titles.addWidget(title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)
        box.addLayout(head)
        # 2ª linha: períodos à esquerda, ações à direita (cabe em 800 px)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.period_buttons: dict[int, QPushButton] = {}
        for hours, label in WINDOW_OPTIONS:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(36)
            btn.setMinimumWidth(56)
            btn.setFont(P.font(P.TEXT_FONT, 13, 600))
            btn.clicked.connect(lambda _c=False, h=hours: self.set_period(h))
            self.period_buttons[hours] = btn
            head.addWidget(btn)
        head.addStretch(1)
        self.copy_btn = QPushButton("Copiar relatório")
        self.copy_btn.setFixedHeight(36)
        self.copy_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.copy_btn.clicked.connect(self.copy_report)
        head.addWidget(self.copy_btn)
        self.export_btn = QPushButton("Exportar CSV")
        self.export_btn.setFixedHeight(36)
        self.export_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.export_btn.clicked.connect(self.export_csv)
        head.addWidget(self.export_btn)
        self.refresh_btn = QPushButton("Atualizar (F5)")
        self.refresh_btn.setFixedHeight(36)
        self.refresh_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self.refresh_btn)
        box.addLayout(head)
        self._style_period_buttons()

        self.notice = QLabel("")
        self.notice.setWordWrap(True)
        self.notice.setFont(P.font(P.TEXT_FONT, 13))
        self.notice.setStyleSheet(_qss_label(P.MUTED))
        box.addWidget(self.notice)

        self.cards_grid = QGridLayout()
        self.cards_grid.setSpacing(14)
        colors = {"received": P.CYCLE_TEXT, "rate": P.TITLE, "ess": P.TITLE,
                  "wallet": P.CONFIRMED}
        self.cards = {key: Card(title, colors[key]) for key, title in CARD_TITLES}
        self._cards_columns = 0
        self._layout_cards(4)
        box.addLayout(self.cards_grid)

        row = QHBoxLayout()
        row.setSpacing(14)
        table_box, table_layout = self._section("Por personagem")
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(170)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeaderItem(0).setTextAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setStyleSheet(
            f"QTableWidget{{background:{P.PANEL};color:{P.TEXT};"
            f"border:1px solid {P.CONTROL_BORDER};font-size:13px}}"
            f"QHeaderView::section{{background:{P.PANEL};color:{P.MUTED};border:0;"
            f"border-bottom:1px solid {P.BORDER};padding:6px;font-weight:600}}"
            f"QTableWidget::item{{border-bottom:1px solid {P.TRACK};padding:4px}}")
        table_layout.addWidget(self.table)
        row.addWidget(table_box, 3)
        chart_box, chart_layout = self._section("ISK líquido por 20 min")
        self.chart = CycleChart()
        chart_layout.addWidget(self.chart, 1)
        legend = QLabel("Barra ciano = 20 min em andamento.")
        legend.setFont(P.font(P.TEXT_FONT, 12))
        legend.setStyleSheet(_qss_label(P.LABEL))
        chart_layout.addWidget(legend)
        row.addWidget(chart_box, 2)
        box.addLayout(row)

        heatmap_box, heatmap_layout = self._section("Atividade de bounty")
        legend = QHBoxLayout()
        legend.setContentsMargins(0, 0, 0, 0)
        legend.setSpacing(2)
        legend.addStretch(1)
        less = QLabel("Menos")
        less.setFont(P.font(P.TEXT_FONT, 10))
        less.setStyleSheet(_qss_label(P.LABEL))
        legend.addWidget(less)
        for level in range(1, 6):
            legend.addWidget(_HeatSwatch(level))
        more = QLabel("Mais")
        more.setFont(P.font(P.TEXT_FONT, 10))
        more.setStyleSheet(_qss_label(P.LABEL))
        legend.addWidget(more)
        heatmap_layout.addLayout(legend)
        self.heatmap = ActivityHeatmap()
        heatmap_layout.addWidget(self.heatmap)
        box.addWidget(heatmap_box)

        self.details_box, details_layout = self._section("Detalhes")
        self.detail_selector = QWidget()
        self.detail_selector_layout = QHBoxLayout(self.detail_selector)
        self.detail_selector_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_selector_layout.setSpacing(6)
        details_layout.addWidget(self.detail_selector)
        self._detail_group = QButtonGroup(self.detail_selector)
        self._detail_group.setExclusive(True)
        self.detail_buttons: dict[int | None, QPushButton] = {}
        self.detail_fleet_button: QPushButton | None = None
        self.add_member_button: QPushButton | None = None
        self.details_tabs = QTabWidget()
        self.details_tabs.setDocumentMode(True)
        self.details_tabs.setStyleSheet(self._details_tabs_style())
        details_layout.addWidget(self.details_tabs)
        box.addWidget(self.details_box)

        self.footer = QLabel("")
        self.footer.setWordWrap(True)
        self.footer.setFont(P.font(P.TEXT_FONT, 13))
        self.footer.setStyleSheet(f"color:{P.MUTED};background:{P.PANEL};"
                                  f"border:1px solid {P.BORDER};border-radius:10px;"
                                  "padding:10px 14px")
        box.addWidget(self.footer)
        box.addStretch(1)
        self._render_details()

    @staticmethod
    def _details_tabs_style() -> str:
        return (
            f"QTabWidget::pane{{background:{P.PANEL};border:1px solid {P.BORDER};"
            f"border-radius:6px;top:-1px}}"
            f"QTabBar::tab{{background:{P.PANEL};color:{P.MUTED};"
            f"border:1px solid {P.CONTROL_BORDER};border-bottom:0;"
            f"border-top-left-radius:6px;border-top-right-radius:6px;"
            f"padding:6px 14px;margin-right:2px}}"
            f"QTabBar::tab:selected{{background:{P.BUTTON};color:{P.TITLE};"
            f"border-bottom:2px solid {P.CYCLE}}}"
            f"QTabBar::tab:hover{{color:{P.TEXT};border-color:{P.SYNC}}}")

    def _section(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("section")
        frame.setStyleSheet(f"#section{{background:{P.PANEL};border:1px solid {P.BORDER};"
                            "border-radius:10px}")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        label = QLabel(title)
        label.setFont(P.font(P.TITLE_FONT, 16, 700))
        label.setStyleSheet(_qss_label(P.TITLE))
        layout.addWidget(label)
        return frame, layout

    def _layout_cards(self, columns: int) -> None:
        if columns == self._cards_columns:
            return
        self._cards_columns = columns
        for card in self.cards.values():
            self.cards_grid.removeWidget(card)
        for i, (key, _title) in enumerate(CARD_TITLES):
            self.cards_grid.addWidget(self.cards[key], i // columns, i % columns)

    # --- Detalhes -------------------------------------------------------
    def _render_details(self) -> None:
        raw = self._last_raw[0] if self._last_raw else None
        stats = (raw or {}).get("stats") or []
        ids = {stat.get("character_id") for stat in stats}
        if self.detail_selection is not None and self.detail_selection not in ids:
            self.detail_selection = None
        self._render_detail_selector(stats)
        self._render_detail_content(raw)

    def _render_detail_selector(self, stats: list[dict]) -> None:
        layout = self.detail_selector_layout
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                self._detail_group.removeButton(widget)
                widget.setParent(None)
                widget.deleteLater()
        self.detail_buttons.clear()
        self.detail_fleet_button = self._detail_button("Fleet", None)
        layout.addWidget(self.detail_fleet_button)
        for stat in stats:
            layout.addWidget(self._detail_button(str(stat.get("name", "?")),
                                                 stat.get("character_id"),
                                                 stat.get("error")))
        self.add_member_button = self._add_member_button()
        layout.addWidget(self.add_member_button)
        layout.addStretch(1)
        chosen = self.detail_buttons.get(self.detail_selection) or self.detail_fleet_button
        chosen.setChecked(True)

    def _detail_button(self, text: str, character_id: int | None,
                       error: str | None = None) -> QPushButton:
        btn = QPushButton(text)
        btn.setCheckable(True)
        btn.setFixedHeight(30)
        btn.setFont(P.font(P.TEXT_FONT, 12, 600))
        # Personagem sem Gamelog: o texto fica na cor de alerta (fg_alerta no Tk).
        color = P.HOSTILE if error else P.MUTED
        checked = P.HOSTILE if error else P.TITLE
        btn.setStyleSheet(
            f"QPushButton{{border-radius:6px;padding:0 12px;border:1px solid {P.BUTTON_BORDER};"
            f"background:transparent;color:{color}}}"
            f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}"
            f"QPushButton:checked{{background:{P.BUTTON};border-color:{P.SYNC};"
            f"color:{checked}}}")
        if error:
            btn.setToolTip(str(error))
        btn.clicked.connect(lambda _checked=False, cid=character_id: self.select_detail(cid))
        self._detail_group.addButton(btn)
        self.detail_buttons[character_id] = btn
        return btn

    def _add_member_button(self) -> QPushButton:
        """Atalho discreto para autorizar personagem na ESI (abre Contas ESI no app)."""
        btn = QPushButton("+ Adicionar personagem")
        btn.setCheckable(False)
        btn.setFixedHeight(30)
        btn.setFont(P.font(P.TEXT_FONT, 12, 600))
        btn.setToolTip("Autorize o personagem na ESI (Contas ESI) para ele entrar na Fleet")
        btn.setStyleSheet(
            f"QPushButton{{border-radius:6px;padding:0 12px;border:1px dashed {P.BUTTON_BORDER};"
            f"background:transparent;color:{P.SYNC_TEXT}}}"
            f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}")
        btn.clicked.connect(lambda _checked=False: self.add_member_requested.emit())
        return btn

    def select_detail(self, character_id: int | None) -> None:
        if character_id is not None and character_id not in self.detail_buttons:
            character_id = None
        self.detail_selection = character_id
        button = self.detail_buttons.get(character_id) or self.detail_fleet_button
        if button is not None:
            button.setChecked(True)
        raw = self._last_raw[0] if self._last_raw else None
        self._render_detail_content(raw)

    def _render_detail_content(self, raw: dict | None) -> None:
        tabs = self.details_tabs
        current = tabs.currentIndex()
        while tabs.count():
            page = tabs.widget(0)
            tabs.removeTab(0)
            if page is not None:
                page.setParent(None)
                page.deleteLater()
        if raw is None:
            sections = []
        elif self.detail_selection is None:
            sections = dd.fleet_details(raw)
        else:
            sections = dd.member_details(raw, self.detail_selection)
        by_tab = {name: [] for name in DETAIL_TABS}
        for section in sections:
            by_tab.get(section.get("tab"), by_tab[DETAIL_TABS[0]]).append(section)
        for name in DETAIL_TABS:
            tabs.addTab(self._detail_tab(by_tab[name]), name)
        tabs.setCurrentIndex(current if 0 <= current < tabs.count() else 0)

    def _detail_tab(self, sections: list[dict]) -> QWidget:
        page = QWidget()
        page.setObjectName("detailTab")
        page.setStyleSheet(f"#detailTab{{background:{P.PANEL}}}")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)
        if not sections:
            empty = QLabel(EMPTY_TAB_TEXT)
            empty.setFont(P.font(P.TEXT_FONT, 13))
            empty.setStyleSheet(_qss_label(P.MUTED))
            layout.addWidget(empty)
        else:
            for section in sections:
                layout.addWidget(self._detail_section_widget(section))
        layout.addStretch(1)
        return page

    def _detail_section_widget(self, section: dict) -> QWidget:
        frame = QWidget()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        title = QLabel(str(section.get("title", "")))
        title.setFont(P.font(P.TITLE_FONT, 13, 700))
        title.setStyleSheet(_qss_label(P.TITLE))
        title.setWordWrap(True)
        layout.addWidget(title)
        subtitle = section.get("subtitle")
        if subtitle:
            sub = QLabel(str(subtitle))
            sub.setFont(P.font(P.TEXT_FONT, 11))
            sub.setStyleSheet(_qss_label(P.MUTED))
            sub.setWordWrap(True)
            layout.addWidget(sub)
        for label, value, role in section.get("lines") or []:
            layout.addWidget(self._detail_line_widget(label, value, role))
        metrics = section.get("metrics") or []
        if metrics:
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(8)
            for i, (label, value, role) in enumerate(metrics):
                grid.addWidget(self._detail_metric_widget(label, value, role),
                               i // 2, i % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            layout.addLayout(grid)
        return frame

    def _detail_line_widget(self, label, value, role) -> QWidget:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(12)
        name = QLabel(str(label))
        name.setFont(P.font(P.TEXT_FONT, 12))
        name.setStyleSheet(_qss_label(P.MUTED))
        name.setWordWrap(True)
        amount = QLabel(str(value))
        amount.setFont(P.font(P.MONO_FONT, 12, 500))
        amount.setStyleSheet(_qss_label(_detail_color(role)))
        amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        amount.setWordWrap(True)
        line.addWidget(name, 3)
        line.addWidget(amount, 2)
        return row

    def _detail_metric_widget(self, label, value, role) -> QWidget:
        cell = QFrame()
        cell.setObjectName("detailMetric")
        cell.setStyleSheet(f"#detailMetric{{background:{P.BUTTON};"
                           f"border:1px solid {P.BORDER};border-radius:6px}}")
        box = QVBoxLayout(cell)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(2)
        name = QLabel(str(label))
        name.setFont(P.font(P.TEXT_FONT, 10, 600))
        name.setStyleSheet(_qss_label(P.MUTED))
        name.setWordWrap(True)
        amount = QLabel(str(value))
        amount.setFont(P.font(P.MONO_FONT, 14, 700))
        amount.setStyleSheet(_qss_label(_detail_color(role)))
        amount.setWordWrap(True)
        box.addWidget(name)
        box.addWidget(amount)
        return cell

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_cards(4 if self.width() >= 1000 else 2)

    def _style_period_buttons(self) -> None:
        for hours, btn in self.period_buttons.items():
            on = hours == self.hours
            btn.setChecked(on)
            btn.setStyleSheet(
                f"QPushButton{{border-radius:6px;padding:0 14px;"
                f"border:1px solid {P.BUTTON_BORDER};"
                f"background:{P.BUTTON if on else 'transparent'};"
                f"color:{P.TITLE if on else P.MUTED}}}"
                f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}")
        for btn in (self.copy_btn, self.export_btn, self.refresh_btn):
            btn.setStyleSheet(
                f"QPushButton{{border-radius:6px;padding:0 14px;border:1px solid {P.BUTTON_BORDER};"
                f"background:{P.BUTTON};color:{P.TEXT}}}"
                f"QPushButton:hover,QPushButton:focus{{border-color:{P.SYNC}}}")

    # --- dados ------------------------------------------------------------
    def set_period(self, hours: int) -> None:
        self.hours = hours
        update_config(dashboard_hours=hours)
        self._style_period_buttons()
        self.refresh()

    def refresh(self) -> None:
        if self._schedule_closed:
            return
        if self.loading:
            self._pending = True
            return
        self.loading = True
        self._gen += 1
        gen, hours = self._gen, self.hours
        self._progress = {} if dm.history.use_history(hours) else None
        progress, index = self._progress, self._index
        self.footer.setText("Indexando Gamelogs…" if progress is not None
                            else "Analisando Gamelogs…")
        for card in self.cards.values():
            card.set("…", "")
        collect, q = self._collect, self._queue
        name, log = self.active_name, self.active_log
        intel_source = self._intel_source

        def worker() -> None:
            try:
                raw = collect(hours, name, log, index=index, progress=progress)
                bridge = read_bridge() if intel_source is None else intel_source()
                q.put((gen, raw, bridge, None))
            except Exception as exc:  # erro vira texto no rodapé, nunca trava a tela
                q.put((gen, None, None, f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=worker, daemon=True).start()
        self.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        try:
            gen, raw, bridge, error = self._queue.get_nowait()
        except queue.Empty:
            progress = self._progress
            if progress and progress.get("total"):
                self.footer.setText(f"Indexando Gamelogs {progress.get('done', 0)}/"
                                    f"{progress['total']}…")
            self.after(POLL_MS, self._poll)
            return
        if gen != self._gen:
            self.after(POLL_MS, self._poll)
            return
        self.loading = False
        if error:
            self.footer.setText(f"Falha ao ler os dados: {error}")
        else:
            if raw.get("index") is not None:
                self._index = raw["index"]
            self.show_data(raw, bridge)
        if self._pending:
            self._pending = False
            self.refresh()

    def copy_report(self) -> None:
        raw = self._last_raw[0] if self._last_raw else None
        stats = (raw or {}).get("stats") or []
        hours = raw["hours"] if raw else self.hours   # período dos números exibidos
        label = "tudo" if not hours else f"{hours} h"
        try:
            text = cycle_report(stats, window_label=label)
        except Exception as exc:  # erro vira texto no rodapé, como no dashboard Tk
            self.footer.setText(f"Relatório falhou: {exc}")
            return
        QApplication.clipboard().setText(text)
        self.footer.setText("Relatório copiado para a área de transferência")

    def export_csv(self) -> None:
        raw = self._last_raw[0] if self._last_raw else None
        stats = (raw or {}).get("stats") or []
        if not stats:
            self.footer.setText("Exportar CSV: sem dados")
            return
        try:
            path = history.export_csv(stats)
        except OSError as exc:
            self.footer.setText(f"Exportar CSV falhou: {exc}")
            return
        self.footer.setText(f"CSV salvo em {path}")

    def show_data(self, raw: dict, bridge=None) -> None:
        out = dm.summarize_dashboard(raw)
        self.last = out
        self._last_raw = (raw, bridge)
        label = dict(WINDOW_OPTIONS).get(raw["hours"], f"{raw['hours']} h")
        members = raw["members"]
        self.subtitle.setText(f"Período: {label} · Fleet de {len(members)} personagem(ns) ESI")
        for key, card in self.cards.items():
            card.set(*out["cards"][key])
        notices = []
        if out["empty"]:
            notices.append(EMPTY_TEXT)
        else:
            notices.append(out["daily"])
            if out["logs_notice"]:
                # O texto do Tk convida a clicar (aba Combate); aqui não há o que clicar.
                notices.append(out["logs_notice"].split(" · clique")[0])
        idle = out["idle"]
        if not out["empty"] and idle.get("minutos") is not None:
            notices.append(idle["mensagem"])
        self.notice.setText(" · ".join(n for n in notices if n))
        warn = out["empty"] or idle.get("parado")
        self.notice.setStyleSheet(_qss_label(P.ESTIMATE if warn else P.MUTED))
        self._fill_table(out["rows"], out["fleet_row"])
        self.chart.set_bins(out["bins"])
        self.heatmap.set_grid(heatmap_grid(raw))
        self._render_details()
        self.footer.setText(out["status"])
        self.chips_changed.emit(self._chips(raw, out, bridge))

    def _fill_table(self, rows: list[dict], fleet: dict | None) -> None:
        lines = list(rows) + ([fleet] if fleet else [])
        self.table.setRowCount(len(lines))
        for r, row in enumerate(lines):
            values = (row["name"], dm._compact_number(row["net"]),
                      dm._compact_number(row["per_hour"]), str(row["events"]),
                      "—" if row["payout"] is None else dm._compact_number(row["payout"]))
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                    item.setFont(P.font(P.MONO_FONT, 13, 500))
                if row is fleet:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setForeground(QColor(P.CYCLE_TEXT))
                elif c == 4 and row["payout"] is not None:
                    item.setForeground(QColor(P.CONFIRMED))
                self.table.setItem(r, c, item)

    @staticmethod
    def _chips(raw: dict, out: dict, bridge) -> dict:
        members = raw["members"]
        with_log = sum(1 for m in members if not m.get("missing"))
        observed = out["observed"]
        chips = {
            "gamelog": ("ok" if members and with_log == len(members)
                        else "parcial" if with_log else "off",
                        f"Gamelog {with_log}/{len(members)}"),
            "wallet": ("ok" if observed.get("members") and observed.get("available")
                       == observed.get("members")
                       else "parcial" if observed.get("available") else "off",
                       f"Wallet ESI {observed.get('available', 0)}/{observed.get('members', 0)}"),
        }
        if bridge is not None:
            estado, alertas, _home = bridge
            text, level = format_intel_line(estado, alertas)
            chips["intel"] = ("alerta" if level == "alerta" else
                              "off" if estado == "off" else "ok",
                              "Intel: alerta" if level == "alerta"
                              else "Intel desligado" if estado == "off" else "Intel ao vivo")
        return chips

    def close_page(self) -> None:
        """A janela fechou: nada mais agenda nem pinta (leituras em voo são descartadas)."""
        self._gen += 1
        self._close_schedule()
