"""Painel de detalhe do sistema (lado direito do mapa).

Dados do SDE/distâncias, ações diretas e três seções vindas do banco:
relatos recentes de intel, kills do zKillboard e contexto DOTLAN. As seções
ficam numa área rolável — listas longas nunca são cortadas nem empurram os
botões para fora.
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGroupBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..intel.models import CLEAR, DIRECTION, QUESTION, SIGHTING
from ..map.renderer import LayoutNode

_CLASS_TEXT = {SIGHTING: "hostil", DIRECTION: "em rota", QUESTION: "pergunta", CLEAR: "clear"}
_CLASS_COLOR = {SIGHTING: "#e05050", DIRECTION: "#e0a030", QUESTION: "#7fa8e8", CLEAR: "#50b878"}


class SystemDetailPanel(QWidget):
    set_home_requested = Signal(int)
    open_in_dotlan_requested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._system_id: int | None = None
        self._build()

    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        self.scroll = scroll

        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        scroll.setWidget(content)

        self.title = QLabel("Selecione um sistema no mapa")
        self.title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        form_box = QGroupBox("Dados do sistema")
        form = QFormLayout(form_box)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.region_value = _wrapping("—")
        self.security_value = _wrapping("—")
        self.distance_value = _wrapping("—")
        self.range_value = _wrapping("—")
        form.addRow("Região:", self.region_value)
        form.addRow("Segurança:", self.security_value)
        form.addRow("Distância do home:", self.distance_value)
        form.addRow("Faixa sonora:", self.range_value)
        layout.addWidget(form_box)

        self.set_home_button = QPushButton("Definir como home")
        self.set_home_button.setEnabled(False)
        self.set_home_button.clicked.connect(self._emit_set_home)
        layout.addWidget(self.set_home_button)

        self.dotlan_button = QPushButton("Abrir no DOTLAN")
        self.dotlan_button.setEnabled(False)
        self.dotlan_button.clicked.connect(self._emit_dotlan)
        layout.addWidget(self.dotlan_button)

        self.reports_text = self._section(layout, "Relatos de intel recentes")
        self.kills_text = self._section(layout, "Kills (zKillboard)")
        self.dotlan_context = self._section(layout, "Contexto DOTLAN (soberania/incursões)")

        layout.addStretch(1)

    def _section(self, layout: QVBoxLayout, title: str) -> QLabel:
        box = QGroupBox(title)
        inner = QVBoxLayout(box)
        label = _wrapping("—")
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        inner.addWidget(label)
        layout.addWidget(box)
        return label

    # ------------------------------------------------------------------ #

    def show_system(
        self,
        node: LayoutNode,
        *,
        home_name: str,
        sound_range: tuple[int, int] | None,
    ) -> None:
        self._system_id = node.system_id
        self.title.setText(node.name)
        self.region_value.setText(node.region_name or f"#{node.region_id}")

        security = "?" if node.security is None else f"{node.security:.2f}"
        self.security_value.setText(security)

        if node.distance is None:
            self.distance_value.setText("sem rota por gates")
            self.range_value.setText("—")
        elif node.is_home:
            self.distance_value.setText("0 (home)")
            self.range_value.setText(_range_text(0, sound_range))
        else:
            self.distance_value.setText(f"{node.distance} jumps de {home_name}")
            self.range_value.setText(_range_text(node.distance, sound_range))

        self.set_home_button.setEnabled(not node.is_home)
        self.dotlan_button.setEnabled(True)

    def show_reports(self, rows) -> None:
        """Lista `ReportRow` (ver `ui.feed_model.system_reports`)."""
        if not rows:
            self.reports_text.setText("Nenhum relato citando este sistema.")
            return
        parts = []
        for row in rows:
            color = _CLASS_COLOR.get(row.mention_class, "#a0a8b8")
            tag = _CLASS_TEXT.get(row.mention_class, row.mention_class)
            parts.append(
                f"<b>{escape(row.eve_time)}</b> "
                f"<span style='color:{color}'>{escape(tag)}</span> · "
                f"{escape(row.author)}<br>{escape(row.text)}"
            )
        self.reports_text.setText("<br><br>".join(parts))

    def show_kills(self, rows) -> None:
        """Lista `KillRow` (ver `ui.feed_model.system_kills`)."""
        if not rows:
            self.kills_text.setText("Nenhuma kill registrada (use --poll-killboard).")
            return
        parts = [
            f"<b>{escape(row.combat_at)}</b> · {row.attackers} atacante(s) "
            f"<a href=\"{escape(row.link, quote=True)}\">zKill</a>"
            for row in rows
        ]
        self.kills_text.setText("<br>".join(parts))

    def show_dotlan(self, rows) -> None:
        """Lista `DotlanContextRow` (ver `ui.feed_model.dotlan_context`)."""
        if not rows:
            self.dotlan_context.setText("Nenhum item importado (use --dotlan-import).")
            return
        parts = []
        for row in rows:
            parts.append(
                f"<b>{escape(row.published)}</b> · {escape(row.kind)} · "
                f"{escape(row.scope)}<br>{escape(row.title)} "
                f"<a href=\"{escape(row.link, quote=True)}\">fonte</a>"
            )
        self.dotlan_context.setText("<br><br>".join(parts))

    def clear(self) -> None:
        self._system_id = None
        self.title.setText("Selecione um sistema no mapa")
        for label in (self.region_value, self.security_value, self.distance_value,
                      self.range_value, self.reports_text, self.kills_text,
                      self.dotlan_context):
            label.setText("—")
        self.set_home_button.setEnabled(False)
        self.dotlan_button.setEnabled(False)

    # ------------------------------------------------------------------ #

    def _emit_set_home(self) -> None:
        if self._system_id is not None:
            self.set_home_requested.emit(self._system_id)

    def _emit_dotlan(self) -> None:
        if self._system_id is not None:
            self.open_in_dotlan_requested.emit(self._system_id)


def _wrapping(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def _range_text(distance: int, sound_range: tuple[int, int] | None) -> str:
    if sound_range is None:
        return "—"
    low, high = sound_range
    inside = low <= distance <= high
    return f"{'dentro' if inside else 'fora'} da faixa {low}–{high}"
