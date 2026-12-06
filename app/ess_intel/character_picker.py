"""Tela de escolha de personagem do ESS-Intel (antes do cronômetro).

Porta em Qt do ``PickerFrame`` do ESS (Tk): lista os personagens que têm
Gamelog (``scan_listeners`` lido numa thread, sem travar a interface), diz se
há sessão ativa e entrega o escolhido ao cronômetro. "Continuar sem personagem"
equivale a ``--sem-personagem``; fechar a janela (X/Esc) cancela o app, e quem
decide encerrar é o shell (abrir o cronômetro não pode terminar o processo).
"""

from __future__ import annotations

import queue
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from evetimer.core.timekeeping import _utc_now
from evetimer.services.gamelogs import scan_listeners

from . import palette as P
from .qt_host import QtScheduleMixin

POLL_MS = 80
SCAN_DELAY_MS = 80


def human_ago(anchor) -> str:
    """Mesmo texto curto do ``_human_ago`` do Tk (``há 5m``, ``há 2h``...)."""
    if not anchor:
        return "inativa"
    diff = (_utc_now() - anchor).total_seconds()
    if diff < 0:
        return "futuro?"
    if diff < 60:
        return f"há {int(diff)}s"
    if diff < 3600:
        return f"há {int(diff // 60)}m"
    return f"há {int(diff // 3600)}h"


def session_text(item: dict) -> str:
    """Linha de estado de um personagem, como no picker do ESS."""
    anchor = item.get("anchor")
    return f"Sessão ativa ({human_ago(anchor)})" if anchor else "Sem sessão ativa no log"


class _CharacterRow(QFrame):
    """Uma linha clicável da lista (nome + estado da sessão)."""

    clicked = Signal(int)
    activated = Signal(int)

    def __init__(self, index: int, item: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.item = item
        self.setObjectName("characterRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 9, 12, 9)
        box.setSpacing(2)
        self.name_label = QLabel(str(item.get("name") or "?"))
        self.name_label.setFont(P.font(P.TEXT_FONT, 14, 600))
        self.name_label.setStyleSheet(f"color:{P.TEXT};background:transparent")
        box.addWidget(self.name_label)
        self.status_label = QLabel(session_text(item))
        self.status_label.setFont(P.font(P.TEXT_FONT, 12))
        color = P.CONFIRMED if item.get("anchor") else P.MUTED
        self.status_label.setStyleSheet(f"color:{color};background:transparent")
        box.addWidget(self.status_label)
        for label in (self.name_label, self.status_label):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        background = P.BUTTON if selected else P.PANEL
        border = P.SYNC if selected else P.CONTROL_BORDER
        self.setStyleSheet(
            f"#characterRow{{background:{background};border:1px solid {border};"
            f"border-radius:8px}}"
            f"#characterRow:hover{{border-color:{P.SYNC}}}")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.index)
        super().mouseDoubleClickEvent(event)


class CharacterPicker(QtScheduleMixin, QWidget):
    """Escolha do personagem antes do cronômetro; o Gamelog é lido em thread."""

    chosen = Signal(object)
    manual_requested = Signal()
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        QWidget.__init__(self, parent)
        self._init_schedule()
        self._queue: queue.Queue = queue.Queue()
        self._gen = 0
        self._loaded_gen = 0
        self._poll_job: int | None = None
        self._rows: list[dict] = []
        self._row_widgets: list[_CharacterRow] = []
        self._selected: dict | None = None
        self._proceeding = False
        self._closed = False
        self.setObjectName("pickerRoot")
        self.setWindowTitle("ESS-Intel · escolha de personagem")
        self.setMinimumSize(420, 360)
        self.resize(560, 620)
        self._build()
        self._apply_style()
        QShortcut(QKeySequence("Esc"), self, activated=self.close)
        self.after(SCAN_DELAY_MS, self.refresh)

    @property
    def rows(self) -> list[dict]:
        """Personagens da última leitura (vazio enquanto lê)."""
        return list(self._rows)

    @property
    def selected(self) -> dict | None:
        return self._selected

    # --- construção -------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget()
        header.setObjectName("pickerHeader")
        head = QHBoxLayout(header)
        head.setContentsMargins(20, 14, 16, 14)
        head.setSpacing(10)
        title = QLabel("Início do rating")
        title.setFont(P.font(P.TITLE_FONT, 20, 700))
        title.setStyleSheet(f"color:{P.TITLE};background:transparent")
        head.addWidget(title)
        head.addStretch(1)
        self.refresh_btn = QPushButton("↻ Atualizar")
        self.refresh_btn.setObjectName("refresh")
        self.refresh_btn.setFixedHeight(32)
        self.refresh_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self.refresh_btn)
        outer.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("pickerBody")
        self.rows_layout = QVBoxLayout(body)
        self.rows_layout.setContentsMargins(16, 12, 16, 12)
        self.rows_layout.setSpacing(8)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)

        footer = QWidget()
        footer.setObjectName("pickerFooter")
        foot = QVBoxLayout(footer)
        foot.setContentsMargins(16, 10, 16, 14)
        foot.setSpacing(8)
        self.status_label = QLabel("lendo Gamelogs…")
        self.status_label.setFont(P.font(P.TEXT_FONT, 12))
        self.status_label.setWordWrap(True)
        foot.addWidget(self.status_label)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.manual_btn = QPushButton("Continuar sem personagem")
        self.manual_btn.setObjectName("manual")
        self.manual_btn.setFixedHeight(34)
        self.manual_btn.setFont(P.font(P.TEXT_FONT, 13, 600))
        self.manual_btn.clicked.connect(self.continue_without_character)
        buttons.addWidget(self.manual_btn)
        buttons.addStretch(1)
        self.start_btn = QPushButton("Iniciar")
        self.start_btn.setObjectName("start")
        self.start_btn.setFixedHeight(34)
        self.start_btn.setFont(P.font(P.TEXT_FONT, 14, 600))
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(self.start_selected)
        buttons.addWidget(self.start_btn)
        foot.addLayout(buttons)
        outer.addWidget(footer)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            f"#pickerRoot{{background:{P.BG}}}"
            f"#pickerHeader{{background:{P.PANEL};border-bottom:1px solid {P.BORDER}}}"
            f"#pickerFooter{{background:{P.PANEL};border-top:1px solid {P.BORDER}}}"
            f"#pickerBody{{background:{P.BG}}}"
            f"QScrollArea{{background:{P.BG};border:0}}"
            f"QLabel{{color:{P.TEXT};background:transparent}}"
            f"QPushButton#refresh{{background:{P.BUTTON};color:{P.TEXT};"
            f"border:1px solid {P.BUTTON_BORDER};border-radius:6px;padding:0 12px}}"
            f"QPushButton#refresh:hover,QPushButton#refresh:focus{{"
            f"border-color:{P.SYNC}}}"
            f"QPushButton#manual{{background:transparent;color:{P.SYNC_TEXT};"
            f"border:1px solid {P.BUTTON_BORDER};border-radius:6px;padding:0 12px}}"
            f"QPushButton#manual:hover,QPushButton#manual:focus{{"
            f"border-color:{P.SYNC}}}"
            f"QPushButton#start{{background:{P.CYCLE};color:{P.ON_CYCLE};"
            f"border:0;border-radius:6px;padding:0 18px}}"
            f"QPushButton#start:focus{{border:1px solid {P.ON_CYCLE}}}"
            f"QPushButton#start:disabled{{background:{P.BUTTON};color:{P.LABEL};"
            f"border:1px solid {P.BUTTON_BORDER}}}")

    # --- leitura dos Gamelogs (thread + agenda Qt) ------------------------
    def refresh(self) -> None:
        """Recomeça a leitura; leituras antigas são descartadas pela geração."""
        if self._schedule_closed:
            return
        self._gen += 1
        gen = self._gen
        self._selected = None
        self._rows = []
        self._clear_rows()
        self.start_btn.setEnabled(False)
        self._set_status("lendo Gamelogs…", P.MUTED)
        target = self._queue

        def worker() -> None:
            try:
                data = scan_listeners()
            except Exception:
                data = []
            target.put((gen, data))

        threading.Thread(target=worker, daemon=True).start()
        if self._poll_job is None:
            self._poll_job = self.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        self._poll_job = None
        if self._schedule_closed:
            return
        while True:
            try:
                gen, data = self._queue.get_nowait()
            except queue.Empty:
                break
            if gen == self._gen:
                self._loaded_gen = gen
                self._on_loaded(data)
        if self._loaded_gen != self._gen:
            self._poll_job = self.after(POLL_MS, self._poll)

    def _on_loaded(self, data: list[dict]) -> None:
        self._rows = list(data or [])
        self._selected = None
        self._row_widgets = []
        self._clear_rows()
        for index, item in enumerate(self._rows):
            row = _CharacterRow(index, item)
            row.clicked.connect(self.select)
            row.activated.connect(self._activate)
            self._row_widgets.append(row)
            self.rows_layout.addWidget(row)
        self.rows_layout.addStretch(1)
        if not self._rows:
            self._set_status("Nenhum Gamelog encontrado.", P.HOSTILE)
            return
        self._set_status(
            f"{len(self._rows)} personagem(ns) — clique para selecionar.", P.SYNC_TEXT)

    def _clear_rows(self) -> None:
        while self.rows_layout.count():
            element = self.rows_layout.takeAt(0)
            widget = element.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._row_widgets = []

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color:{color};background:transparent")

    # --- seleção e ações --------------------------------------------------
    def select(self, index: int) -> None:
        if not 0 <= index < len(self._rows):
            return
        self._selected = self._rows[index]
        for i, row in enumerate(self._row_widgets):
            row.set_selected(i == index)
        self.start_btn.setEnabled(True)
        self._set_status(f"Selecionado: {self._selected.get('name') or '?'}", P.CONFIRMED)

    def _activate(self, index: int) -> None:
        self.select(index)
        self.start_selected()

    def start_selected(self) -> None:
        """Inicia o cronômetro com o personagem escolhido (botão ou duplo clique)."""
        if self._selected is None:
            self._set_status("Selecione um personagem primeiro.", P.HOSTILE)
            return
        self._proceeding = True
        self.hide()
        self.chosen.emit(dict(self._selected))

    def continue_without_character(self) -> None:
        """Cronômetro manual (equivale a ``--sem-personagem``)."""
        self._proceeding = True
        self.hide()
        self.manual_requested.emit()

    # --- janela -----------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        self._close_schedule()
        if not self._closed:
            self._closed = True
            if not self._proceeding:
                self.cancelled.emit()
        # A leitura roda numa thread: some com a janela pelo deleteLater.
        self.deleteLater()
        super().closeEvent(event)
