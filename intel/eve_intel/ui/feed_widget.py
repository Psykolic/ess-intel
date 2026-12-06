"""Feed de eventos (Qt): tabela cronológica do que foi reportado.

Papel da janela: só **desenhar** o que `ui/feed_model.py` decide — cada linha
vem de um `FeedRow`; a seleção é reenviada para o mapa e o painel de detalhe
(`event_selected`), e o duplo clique abre a linha original (`event_activated`,
que a janela traduz em abrir o chatlog do arquivo observado).

Sinais:

- `event_selected(int)` — `event_id` selecionado (sincroniza mapa/detalhe);
- `event_activated(int)` — duplo clique/clique duplo: abrir a evidência.

Sem PySide6 este módulo não importa (a janela é opcional no app).
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..utils.logging import get_logger
from .feed_model import FeedRow, format_age

log = get_logger("ui.feed")

# índice-raiz imutável: chamar QModelIndex() no default de cada override
# construiria um novo a cada avaliação da assinatura (B008)
_ROOT_INDEX = QModelIndex()

COLUMNS = ("Hora (EVE)", "Sistemas", "Relato", "Idade", "Contas")
COL_SYSTEMS = 1
COL_EVENT = 0  # role customizado do event_id


class FeedTableModel(QAbstractTableModel):
    """Modelo de tabela sobre `FeedRow`s (imutáveis, um por evento)."""

    def __init__(self, rows: list[FeedRow] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[FeedRow] = list(rows or [])

    # ------------------------------------------------------------------ #
    # API de dados                                                        #
    # ------------------------------------------------------------------ #

    def set_rows(self, rows: list[FeedRow]) -> None:
        rows = list(rows)
        same_events = len(rows) == len(self._rows) and all(
            new.event_id == old.event_id for new, old in zip(rows, self._rows, strict=True)
        )
        if same_events:
            # Refresh de 1 s sem evento novo (só idade/contagens mudam): avisa
            # dataChanged em vez de recriar o modelo — a view repinta só o que
            # está visível e a seleção é preservada.
            self._rows = rows
            if rows:
                self.dataChanged.emit(
                    self.index(0, 0), self.index(len(rows) - 1, len(COLUMNS) - 1)
                )
            return
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_at(self, index: int) -> FeedRow | None:
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None

    def row_for_event(self, event_id: int) -> int:
        for position, row in enumerate(self._rows):
            if row.event_id == event_id:
                return position
        return -1

    # ------------------------------------------------------------------ #
    # QAbstractTableModel                                                #
    # ------------------------------------------------------------------ #

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.row_at(index.row())
        if row is None:
            return None

        if role == Qt.ItemDataRole.UserRole:
            return row.event_id
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(row)
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._foreground(row, index.column())
        if role == Qt.ItemDataRole.FontRole and index.column() == COL_SYSTEMS:
            font = QFont()
            font.setBold(bool(row.systems))
            return font
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        column = index.column()
        if column == 0:
            return row.eve_time
        if column == COL_SYSTEMS:
            return row.systems or "—"
        if column == 2:
            return row.original_text
        if column == 3:
            return format_age(row.age_minutes)
        if column == 4:
            return str(row.observations) if row.observations > 1 else ""
        return None

    def headerData(self, section: int, orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(COLUMNS):
            return COLUMNS[section]
        return None

    # ------------------------------------------------------------------ #

    def _tooltip(self, row: FeedRow) -> str:
        parts = [
            f"{row.channel} · {row.author}",
            f"hora EVE: {row.eve_time}",
        ]
        if row.systems:
            parts.append(f"sistemas: {row.systems}")
        if row.classes:
            parts.append(f"classes: {row.classes}")
        if row.sound:
            parts.append("som: sim (dentro da faixa)")
        if row.ambiguous:
            parts.append("menção ambígua: evidência mantida, som suprimido")
        parts.append(f"visto por {row.observations} conta(s)")
        return "\n".join(parts)

    def _foreground(self, row: FeedRow, column: int) -> QColor | None:
        if not row.is_recent and column in (0, 2):
            return QColor(Qt.GlobalColor.darkGray)  # expirado: some do destaque
        if row.sound:
            return QColor(0xE8, 0x9C, 0x2B)  # âmbar: alertou
        return None


class FeedWidget(QWidget):
    """Tabela do feed com seleção e ativação de eventos."""

    event_selected = Signal(int)
    event_activated = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._model = FeedTableModel(parent=self)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self.title = QLabel("Eventos de intel")
        self.title.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.title)

        self.table = QTableView(self)
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        for column in (0, 4):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        # Idade: largura fixa para o maior texto ("23 h 59"), senão a coluna
        # encolhe para os valores visíveis e "35 min" vira "35 ...".
        metrics = QFontMetrics(self.table.font())
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Fixed
        )
        self.table.setColumnWidth(
            3, max(metrics.horizontalAdvance("23 h 59"),
                   metrics.horizontalAdvance("Idade")) + 16
        )
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.clicked.connect(self._on_clicked)
        layout.addWidget(self.table)

    # ------------------------------------------------------------------ #
    # Dados                                                              #
    # ------------------------------------------------------------------ #

    def set_rows(self, rows: list[FeedRow]) -> None:
        self._model.set_rows(rows)

    @property
    def row_count(self) -> int:
        """Nº de linhas no feed (para testes e diagnósticos)."""
        return self._model.rowCount()

    def select_event(self, event_id: int) -> None:
        """Seleciona a linha do evento (sincronização vinda do mapa)."""
        position = self._model.row_for_event(event_id)
        if position < 0:
            return
        self.table.selectRow(position)
        self.table.scrollTo(self._model.index(position, 0))

    @property
    def selected_event_id(self) -> int | None:
        selection = self.table.selectionModel()
        if selection is None:
            return None
        index = selection.currentIndex()
        if not index.isValid():
            return None
        return self._model.row_at(index.row()).event_id  # type: ignore[union-attr]

    # ------------------------------------------------------------------ #
    # Sinais                                                             #
    # ------------------------------------------------------------------ #

    def _on_double_click(self, index) -> None:
        row = self._model.row_at(index.row())
        if row is not None:
            self.event_activated.emit(row.event_id)

    def _on_clicked(self, index) -> None:
        row = self._model.row_at(index.row())
        if row is not None:
            self.event_selected.emit(row.event_id)


__all__ = [
    "FeedTableModel",
    "FeedWidget",
]
