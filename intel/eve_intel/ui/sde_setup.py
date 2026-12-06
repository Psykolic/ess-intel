"""Painel de primeira execução: baixar os dados do mapa sem terminal.

Ocupa o lugar do antigo aviso em texto. Mostra uma explicação curta, o campo
"Sistema home" e o botão de download. Sem SDE, o botão baixa e importa; com o
SDE importado mas o home desconhecido, só o campo aparece (nada de baixar de
novo). Toda a leitura/gravação fica na janela (`ui/main_window.py`) e na
thread de trabalho (`ui/sde_import_worker.py`); aqui só se desenha o estado e
se emitem pedidos.

Sem cores fixas: as folhas de estilo do app (claro/escuro) continuam mandando.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

# Largura útil da coluna central. Em janela mais estreita, ela encolhe; os
# rótulos com quebra de linha não têm alinhamento de layout (que colapsaria o
# heightForWidth e cortaria o texto).
CONTENT_WIDTH = 560

NO_SDE_TEXT = (
    "Os dados do mapa do EVE Online (SDE) ainda não estão neste computador. "
    "Eles trazem os sistemas, as regiões e as rotas usados pelo mapa e pelos "
    "alertas. Baixe uma vez (cerca de 100 MB); só é preciso baixar de novo "
    "quando o jogo for atualizado."
)

HOME_MISSING_TEXT = (
    "Os dados do mapa já estão importados, mas o sistema home '{home}' não "
    "existe neles. Corrija o nome abaixo e salve — não é preciso baixar os "
    "dados de novo."
)

DOWNLOAD_LABEL = "Baixar dados do mapa (~100 MB)"
RETRY_LABEL = "Tentar de novo"
SAVE_LABEL = "Salvar home"


class _ContentColumn(QWidget):
    """Coluna central de largura útil que encolhe em janela estreita.

    O `sizeHint` pede a largura da coluna; sem largura mínima, um layout mais
    estreito pode encolhê-la e o heightForWidth dos rótulos é recalculado.
    """

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(CONTENT_WIDTH, hint.height())


class SdeSetupPanel(QWidget):
    """Explicação + home + botão de download (sem tocar no banco)."""

    download_requested = Signal()
    save_home_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._build()

    # ------------------------------------------------------------------ #
    # Construção                                                          #
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(12)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)

        column = _ContentColumn(self)
        column.setMaximumWidth(CONTENT_WIDTH)
        column.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        inner = QVBoxLayout(column)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(12)

        self.explanation_label = QLabel(NO_SDE_TEXT, column)
        self.explanation_label.setWordWrap(True)
        self.explanation_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self.explanation_label)

        self.message_label = QLabel("", column)
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self.message_label)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.home_edit = QLineEdit(column)
        self.home_edit.setMinimumWidth(260)
        self.home_edit.setPlaceholderText("Nome do sistema home")
        form.addRow("Sistema home:", self.home_edit)
        form_box = QWidget(column)
        form_box.setLayout(form)
        inner.addWidget(form_box, alignment=Qt.AlignmentFlag.AlignHCenter)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.download_button = QPushButton(DOWNLOAD_LABEL, column)
        self.download_button.clicked.connect(lambda: self.download_requested.emit())
        self.retry_button = QPushButton(RETRY_LABEL, column)
        self.retry_button.clicked.connect(lambda: self.download_requested.emit())
        self.save_button = QPushButton(SAVE_LABEL, column)
        self.save_button.clicked.connect(lambda: self.save_home_requested.emit())
        for button in (self.download_button, self.retry_button, self.save_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        inner.addLayout(buttons)

        self.progress_label = QLabel("", column)
        self.progress_label.setWordWrap(True)
        self.progress_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self.progress_label)

        row.addWidget(column)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        self._show_message("")
        self._show_progress("")
        self.retry_button.hide()
        self.save_button.hide()

    # ------------------------------------------------------------------ #
    # Estados                                                            #
    # ------------------------------------------------------------------ #

    def show_no_sde(self, home_name: str) -> None:
        """Primeira execução: explica o download e mantém o campo de home."""
        self.explanation_label.setText(NO_SDE_TEXT)
        self.message_label.hide()
        self.home_edit.setEnabled(True)
        if not self.home_edit.text().strip():
            self.home_edit.setText(home_name or "")
        self._buttons(download=True, retry=False, save=False)
        self._show_progress("")
        self.show()

    def show_home_missing(self, home_name: str, message: str | None = None) -> None:
        """SDE já importado, home inexistente (ou digitado errado): só o campo."""
        self.explanation_label.setText("Os dados do mapa já estão importados.")
        self.message_label.setText(message or HOME_MISSING_TEXT.format(home=home_name))
        self.message_label.show()
        self.home_edit.setText(home_name or "")
        self.home_edit.setEnabled(True)
        self._buttons(download=False, retry=False, save=True)
        self._show_progress("")
        self.show()

    def start_download(self) -> None:
        """Botão apertado: desabilita tudo enquanto o trabalho corre."""
        self.message_label.hide()
        self.home_edit.setEnabled(False)
        self._buttons(download=False, retry=False, save=False)
        self.show_download_progress(0, None)

    def show_download_progress(self, downloaded: int, total: int | None) -> None:
        done = _megabytes(downloaded)
        if total:
            text = f"Baixando dados do mapa… {done} MB de {_megabytes(total)} MB"
        else:
            text = f"Baixando dados do mapa… {done} MB"
        self._show_progress(text)

    def show_importing(self) -> None:
        self._show_progress(
            "Download concluído. Importando os dados do mapa… "
            "(pode levar alguns segundos)"
        )

    def show_error(self, message: str) -> None:
        """Falha de download/importação: mensagem clara e botão de repetir."""
        self.home_edit.setEnabled(True)
        self.message_label.setText(message)
        self.message_label.show()
        self._buttons(download=False, retry=True, save=False)
        self._show_progress("")
        self.show()

    def show_home_error(self, home_name: str, message: str) -> None:
        """Home inválido (ou erro ao salvar): campo continua para corrigir."""
        self.show_home_missing(home_name, message)

    # ------------------------------------------------------------------ #
    # Leitura                                                             #
    # ------------------------------------------------------------------ #

    def home_name(self) -> str:
        return self.home_edit.text().strip()

    # ------------------------------------------------------------------ #
    # Interno                                                             #
    # ------------------------------------------------------------------ #

    def _buttons(
        self, *, download: bool, retry: bool, save: bool
    ) -> None:
        self._set_button(self.download_button, download)
        self._set_button(self.retry_button, retry)
        self._set_button(self.save_button, save)

    @staticmethod
    def _set_button(button: QPushButton, shown: bool) -> None:
        button.setEnabled(shown)
        if shown:
            button.show()
        else:
            button.hide()

    def _show_message(self, text: str) -> None:
        self.message_label.setText(text)
        if text:
            self.message_label.show()
        else:
            self.message_label.hide()

    def _show_progress(self, text: str) -> None:
        self.progress_label.setText(text)
        if text:
            self.progress_label.show()
        else:
            self.progress_label.hide()


def _megabytes(value: int) -> str:
    return f"{value / (1024 * 1024):.1f}".replace(".", ",")


__all__ = [
    "DOWNLOAD_LABEL",
    "HOME_MISSING_TEXT",
    "NO_SDE_TEXT",
    "RETRY_LABEL",
    "SAVE_LABEL",
    "SdeSetupPanel",
]
