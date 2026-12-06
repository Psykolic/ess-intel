"""Janela de configuração (fase 4): abas Geral, Canais, Mapa, Vocabulário, Avançado.

Só desenha. Rascunho, validação e aplicação vivem em `ui/config_model.py`.
O diálogo devolve o rascunho em `draft()`; quem chamou aplica com
`apply_draft` (ordem segura) e adota as prefs novas. Cancelar não muda nada.

`CONTROLLED_FIELDS` lista os campos das prefs com controle aqui; os demais
estão em `config_model.EXCLUDED_FIELDS`, com o motivo (o teste confere que
juntos cobrem todas as prefs).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config.defaults import (
    OVERLAY_HIDE_RANGE,
    OVERLAY_OPACITY_RANGE,
    VALID_LOG_LEVELS,
)
from ..map.renderer import MODE_PROXIMIDADE, MODE_REGIAO
from .config_model import (
    CONTROLLED_FIELDS,
    ChannelInfo,
    ConfigDraft,
    Validation,
    discover_channels,
)

Validator = Callable[[ConfigDraft], Validation]


class _ScanSignals(QObject):
    finished = Signal(object)   # list[ChannelInfo] | Exception


class _ScanTask(QRunnable):
    """Varredura de canais fora da thread da interface (5 mil+ arquivos)."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.folder = folder
        self.signals = _ScanSignals()

    def run(self) -> None:
        try:
            result: object = discover_channels(self.folder)
        except Exception as exc:  # devolvido à GUI, que mostra a mensagem
            result = exc
        self.signals.finished.emit(result)


class ConfigDialog(QDialog):
    def __init__(
        self,
        draft: ConfigDraft,
        *,
        system_names: Sequence[str] = (),
        default_log_folder: str | None = None,
        validator: Validator | None = None,
        player=None,
        radar_preview: Callable[[object], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configuração — EVE Intel")
        self.setMinimumSize(620, 520)
        self._draft = draft
        self._validator = validator
        self._player = player
        self._radar_preview = radar_preview
        self._default_log_folder = default_log_folder
        self._scan_task: _ScanTask | None = None
        self.validation: Validation | None = None

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_general(system_names), "Geral")
        self.tabs.addTab(self._build_channels(), "Canais")
        self.tabs.addTab(self._build_map(), "Mapa")
        self.tabs.addTab(self._build_vocabulary(), "Vocabulário")
        self.tabs.addTab(self._build_advanced(), "Avançado")
        layout.addWidget(self.tabs)

        self.problems = QLabel("")
        self.problems.setWordWrap(True)
        # Cor vem do tema (QLabel[warning=...]): nada de hex fora da paleta.
        self.problems.setProperty("warning", True)
        layout.addWidget(self.problems)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        # Os textos padrão do Qt vêm em inglês sem um tradutor carregado: o app
        # é em português, então os botões padrão também são.
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("OK")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        self.buttons = buttons
        layout.addWidget(buttons)

        self._load(draft)

    # ------------------------------------------------------------------ #
    # Abas                                                                #
    # ------------------------------------------------------------------ #

    def _build_general(self, system_names: Sequence[str]) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)

        self.home_edit = QLineEdit(page)
        if system_names:
            completer = QCompleter(sorted(system_names), self.home_edit)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            self.home_edit.setCompleter(completer)
        form.addRow("Sistema home:", self.home_edit)

        self.min_spin = QSpinBox(page)
        self.max_spin = QSpinBox(page)
        for spin in (self.min_spin, self.max_spin):
            spin.setRange(0, 99)
            spin.setSuffix(" jumps")
        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("de"))
        range_row.addWidget(self.min_spin)
        range_row.addWidget(QLabel("até"))
        range_row.addWidget(self.max_spin)
        range_row.addStretch(1)
        form.addRow("Alerta sonoro:", range_row)
        form.addRow("", _hint("Inclusivo nas duas pontas; o home é 0 jump."))

        self.sound_edit = QLineEdit(page)
        self.sound_edit.setPlaceholderText("vazio = som do sistema")
        choose = QPushButton("Escolher…", page)
        choose.clicked.connect(self._choose_sound)
        self.test_sound_button = QPushButton("Testar", page)
        self.test_sound_button.clicked.connect(self._test_sound)
        clear = QPushButton("Limpar", page)
        clear.clicked.connect(self.sound_edit.clear)
        sound_row = QHBoxLayout()
        for widget in (self.sound_edit, choose, self.test_sound_button, clear):
            sound_row.addWidget(widget)
        form.addRow("Som (.wav):", sound_row)
        return page

    def _build_channels(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit(page)
        self.folder_edit.setPlaceholderText(
            self._default_log_folder or "vazio = pasta padrão do cliente EVE"
        )
        choose = QPushButton("Escolher…", page)
        choose.clicked.connect(self._choose_folder)
        self.scan_button = QPushButton("Escanear canais", page)
        self.scan_button.clicked.connect(self.scan_channels)
        folder_row.addWidget(QLabel("Pasta de chatlogs:"))
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(choose)
        folder_row.addWidget(self.scan_button)
        layout.addLayout(folder_row)

        self.channel_list = QListWidget(page)
        layout.addWidget(self.channel_list, 1)

        add_row = QHBoxLayout()
        self.channel_edit = QLineEdit(page)
        self.channel_edit.setPlaceholderText("nome exato do canal (como no cabeçalho do log)")
        add = QPushButton("Adicionar", page)
        add.clicked.connect(self._add_channel_from_edit)
        add_row.addWidget(self.channel_edit, 1)
        add_row.addWidget(add)
        layout.addLayout(add_row)

        self.scan_status = _hint(
            "Nenhum canal marcado = todos os canais são lidos. A escolha vale "
            "assim que salvar (a janela processa os chatlogs ao vivo)."
        )
        layout.addWidget(self.scan_status)
        return page

    def _build_map(self) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self.mode_combo = QComboBox(page)
        self.mode_combo.addItem("Proximidade", MODE_PROXIMIDADE)
        self.mode_combo.addItem("Região", MODE_REGIAO)
        form.addRow("Modo inicial:", self.mode_combo)
        self.theme_combo = QComboBox(page)
        self.theme_combo.addItem("Escuro (marinho/ciano)", "dark")
        self.theme_combo.addItem("Claro (padrão do sistema)", "light")
        form.addRow("Tema da janela:", self.theme_combo)
        self.motion_check = QCheckBox(
            "Reduzir animações (sem pulso; ícones e texto mantêm a leitura)"
        )
        form.addRow("", self.motion_check)

        title = QLabel("<b>Faixa de radar</b> — overlay compacto que só aparece em alerta")
        form.addRow(title)
        self.overlay_check = QCheckBox("Mostrar a faixa quando chegar um alerta")
        form.addRow("", self.overlay_check)
        self.overlay_position_combo = QComboBox(page)
        self.overlay_position_combo.addItem("Topo (centro)", "top")
        self.overlay_position_combo.addItem("Topo (esquerda)", "top-left")
        self.overlay_position_combo.addItem("Topo (direita)", "top-right")
        self.overlay_position_combo.addItem("Base (centro)", "bottom")
        self.overlay_position_combo.addItem("Base (esquerda)", "bottom-left")
        self.overlay_position_combo.addItem("Base (direita)", "bottom-right")
        form.addRow("Posição:", self.overlay_position_combo)
        self.overlay_screen_combo = QComboBox(page)
        form.addRow("Monitor:", self.overlay_screen_combo)
        self.overlay_hide_spin = QSpinBox(page)
        self.overlay_hide_spin.setRange(*OVERLAY_HIDE_RANGE)
        self.overlay_hide_spin.setSuffix(" s")
        form.addRow("Some depois de:", self.overlay_hide_spin)
        self.overlay_opacity_spin = QSpinBox(page)
        self.overlay_opacity_spin.setRange(*OVERLAY_OPACITY_RANGE)
        self.overlay_opacity_spin.setSuffix(" %")
        form.addRow("Opacidade:", self.overlay_opacity_spin)
        self.overlay_click_check = QCheckBox(
            "Cliques atravessam a faixa (não atrapalha o jogo; sem isso, um clique a fecha)"
        )
        form.addRow("", self.overlay_click_check)
        self.test_radar_button = QPushButton("Testar faixa", page)
        self.test_radar_button.setEnabled(self._radar_preview is not None)
        self.test_radar_button.clicked.connect(self._test_radar)
        form.addRow("", self.test_radar_button)
        form.addRow("", _hint(
            "Use o EVE em janela ou janela sem bordas: tela cheia exclusiva cobre "
            "qualquer overlay. A faixa nunca rouba o foco do jogo."
        ))
        return page

    def _build_vocabulary(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("Abreviações de sistema (uma palavra → nome do sistema no SDE):"))
        self.systems_table = _pair_table(page, ("Abreviação", "Sistema"))
        layout.addWidget(self.systems_table, 2)
        layout.addLayout(_table_buttons(page, self.systems_table))
        layout.addWidget(QLabel(
            "Gírias (palavra do canal → palavra canônica) — guardadas no YAML, mas "
            "ainda não mudam a interpretação:"
        ))
        self.aliases_table = _pair_table(page, ("Gíria", "Palavra"))
        layout.addWidget(self.aliases_table, 1)
        layout.addLayout(_table_buttons(page, self.aliases_table))
        layout.addWidget(_hint(
            "Grava vocabulary.yaml (comentários feitos à mão não são mantidos). "
            "Vale assim que salvar."
        ))
        return page

    def _build_advanced(self) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self.expiry_spin = QSpinBox(page)
        self.expiry_spin.setRange(1, 24 * 60)
        self.expiry_spin.setSuffix(" min")
        form.addRow("Idade máxima do relato:", self.expiry_spin)
        form.addRow("", _hint("Depois disso o sistema mostra “sem intel recente”."))
        self.log_level_combo = QComboBox(page)
        for level in VALID_LOG_LEVELS:
            self.log_level_combo.addItem(level, level)
        form.addRow("Nível de log:", self.log_level_combo)
        form.addRow("", _hint("Vale no próximo início do aplicativo."))
        return page

    # ------------------------------------------------------------------ #
    # Rascunho ⇄ controles                                                #
    # ------------------------------------------------------------------ #

    def _load(self, draft: ConfigDraft) -> None:
        prefs = draft.prefs
        self.home_edit.setText(prefs.home_system)
        self.min_spin.setValue(prefs.min_jumps)
        self.max_spin.setValue(prefs.max_jumps)
        self.sound_edit.setText(prefs.sound_file or "")
        self.folder_edit.setText(prefs.log_folder or "")
        self.channel_list.clear()
        for channel in prefs.channels:
            self._add_channel(channel, checked=True)
        self.mode_combo.setCurrentIndex(max(self.mode_combo.findData(prefs.map_mode), 0))
        self.motion_check.setChecked(prefs.reduced_motion)
        self.theme_combo.setCurrentIndex(max(self.theme_combo.findData(prefs.theme), 0))
        self.overlay_check.setChecked(prefs.overlay_enabled)
        self.overlay_position_combo.setCurrentIndex(
            max(self.overlay_position_combo.findData(prefs.overlay_position), 0)
        )
        _fill_screens(self.overlay_screen_combo, prefs.overlay_screen)
        self.overlay_hide_spin.setValue(prefs.overlay_hide_seconds)
        self.overlay_opacity_spin.setValue(prefs.overlay_opacity)
        self.overlay_click_check.setChecked(prefs.overlay_click_through)
        self.expiry_spin.setValue(prefs.expiry_minutes)
        self.log_level_combo.setCurrentIndex(
            max(self.log_level_combo.findData(prefs.log_level), 0)
        )
        _fill_table(self.systems_table, draft.vocab_systems)
        _fill_table(self.aliases_table, draft.vocab_aliases)

    def draft(self) -> ConfigDraft:
        """Rascunho com os valores atuais dos controles (não grava nada)."""
        prefs = self._draft.prefs
        prefs.home_system = self.home_edit.text().strip()
        prefs.min_jumps = self.min_spin.value()
        prefs.max_jumps = self.max_spin.value()
        prefs.sound_file = self.sound_edit.text().strip() or None
        prefs.log_folder = self.folder_edit.text().strip() or None
        prefs.channels = self.checked_channels()
        prefs.map_mode = self.mode_combo.currentData()
        prefs.reduced_motion = self.motion_check.isChecked()
        prefs.theme = self.theme_combo.currentData()
        prefs.overlay_enabled = self.overlay_check.isChecked()
        prefs.overlay_position = self.overlay_position_combo.currentData()
        prefs.overlay_screen = self.overlay_screen_combo.currentData() or ""
        prefs.overlay_hide_seconds = self.overlay_hide_spin.value()
        prefs.overlay_opacity = self.overlay_opacity_spin.value()
        prefs.overlay_click_through = self.overlay_click_check.isChecked()
        prefs.expiry_minutes = self.expiry_spin.value()
        prefs.log_level = self.log_level_combo.currentData()
        self._draft.vocab_systems = _read_table(self.systems_table)
        self._draft.vocab_aliases = _read_table(self.aliases_table)
        return self._draft

    # ------------------------------------------------------------------ #
    # Canais                                                              #
    # ------------------------------------------------------------------ #

    def checked_channels(self) -> list[str]:
        result = []
        for row in range(self.channel_list.count()):
            item = self.channel_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(item.data(Qt.ItemDataRole.UserRole))
        return result

    def _find_channel(self, name: str) -> QListWidgetItem | None:
        for row in range(self.channel_list.count()):
            item = self.channel_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == name:
                return item
        return None

    def _add_channel(self, name: str, *, checked: bool, info: ChannelInfo | None = None) -> None:
        item = self._find_channel(name)
        if item is None:
            item = QListWidgetItem(name, self.channel_list)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        if info is not None:
            accounts = ", ".join(info.listeners) or "—"
            item.setText(f"{name}    ({len(info.listeners)} conta(s): {accounts})")
            item.setToolTip(f"{info.files} arquivo(s) recente(s); último {info.last_seen}")

    def _add_channel_from_edit(self) -> None:
        name = self.channel_edit.text().strip()
        if name:
            self._add_channel(name, checked=True)
            self.channel_edit.clear()

    def scan_channels(self) -> None:
        folder = self.folder_edit.text().strip() or self._default_log_folder
        if not folder:
            self.scan_status.setText("Informe a pasta de chatlogs para escanear.")
            return
        self.scan_button.setEnabled(False)
        self.scan_status.setText(f"Escaneando {folder}…")
        task = _ScanTask(folder)
        task.signals.finished.connect(self.on_scan_finished)
        self._scan_task = task   # mantém os sinais vivos até o fim
        QThreadPool.globalInstance().start(task)

    def on_scan_finished(self, result: object) -> None:
        self.scan_button.setEnabled(True)
        if isinstance(result, Exception):
            self.scan_status.setText(f"Falha ao escanear: {result}")
            return
        channels: list[ChannelInfo] = list(result or [])
        for info in channels:
            self._add_channel(info.name, checked=False, info=info)
        self.scan_status.setText(
            f"{len(channels)} canal(is) nos chatlogs recentes. Nenhum marcado = todos."
        )

    # ------------------------------------------------------------------ #
    # Ações                                                               #
    # ------------------------------------------------------------------ #

    def _choose_sound(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Som de alerta", "", "WAV (*.wav)")
        if path:
            self.sound_edit.setText(path)

    def _choose_folder(self) -> None:
        start = self.folder_edit.text() or self._default_log_folder or ""
        path = QFileDialog.getExistingDirectory(self, "Pasta de chatlogs", start)
        if path:
            self.folder_edit.setText(path)

    def _test_sound(self) -> None:
        if self._player is None:
            return
        path = self.sound_edit.text().strip() or None
        if path and not Path(path).is_file():
            self.problems.setText(f"Som: arquivo não encontrado: {path}")
            return
        try:
            self._player.play(path)
        except Exception as exc:  # som nunca derruba a janela
            self.problems.setText(f"Som: falha ao tocar ({exc})")

    def _test_radar(self) -> None:
        """Mostra um alerta de exemplo com as opções atuais (nada é salvo)."""
        if self._radar_preview is None:
            return
        self._radar_preview(copy.deepcopy(self.draft().prefs))

    def _on_accept(self) -> None:
        draft = self.draft()
        if self._validator is not None:
            self.validation = self._validator(draft)
            if not self.validation.ok:
                self._shown_warnings = None
                self.problems.setText("\n".join(self.validation.errors))
                return
            warnings = "\n".join(self.validation.warnings)
            # avisos não bloqueiam, mas são vistos: 1º OK mostra, 2º OK salva
            if warnings and warnings != getattr(self, "_shown_warnings", None):
                self._shown_warnings = warnings
                self.problems.setText(warnings + "\nOK de novo para salvar assim.")
                return
        self.accept()


# ---------------------------------------------------------------------- #


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    # Cor de ajuda vem do tema (QLabel[hint=...]); a paleta padrão também cobre
    # o avulso, onde não há folha de estilo compartilhada.
    label.setProperty("hint", True)
    return label


def _fill_screens(combo: QComboBox, saved: str) -> None:
    """Telas conectadas (nome + resolução); a salva e ausente não some."""
    combo.clear()
    combo.addItem("Tela principal", "")
    for screen in QGuiApplication.screens():
        size = screen.geometry()
        combo.addItem(f"{screen.name()} — {size.width()}×{size.height()}", screen.name())
    if saved and combo.findData(saved) < 0:
        combo.addItem(f"{saved} (desconectado)", saved)
    combo.setCurrentIndex(max(combo.findData(saved), 0))


def _pair_table(parent: QWidget, headers: tuple[str, str]) -> QTableWidget:
    table = QTableWidget(0, 2, parent)
    table.setHorizontalHeaderLabels(list(headers))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    return table


def _table_buttons(parent: QWidget, table: QTableWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    add = QPushButton("Adicionar linha", parent)
    remove = QPushButton("Remover selecionada", parent)
    add.clicked.connect(lambda: _append_row(table, "", ""))
    remove.clicked.connect(lambda: _remove_selected(table))
    row.addWidget(add)
    row.addWidget(remove)
    row.addStretch(1)
    return row


def _append_row(table: QTableWidget, key: str, value: str) -> None:
    row = table.rowCount()
    table.insertRow(row)
    table.setItem(row, 0, QTableWidgetItem(key))
    table.setItem(row, 1, QTableWidgetItem(value))
    if not key:
        table.setCurrentCell(row, 0)


def _remove_selected(table: QTableWidget) -> None:
    rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
    for row in rows:
        table.removeRow(row)


def _fill_table(table: QTableWidget, rows: Sequence[tuple[str, str]]) -> None:
    table.setRowCount(0)
    for key, value in rows:
        _append_row(table, key, value)


def _read_table(table: QTableWidget) -> list[tuple[str, str]]:
    result = []
    for row in range(table.rowCount()):
        cells = [table.item(row, column) for column in (0, 1)]
        key, value = ((cell.text().strip() if cell else "") for cell in cells)
        if key or value:   # linha totalmente vazia é ignorada
            result.append((key, value))
    return result


__all__ = ["CONTROLLED_FIELDS", "ConfigDialog"]
