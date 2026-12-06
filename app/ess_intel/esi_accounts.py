"""Contas ESI em Qt (ESS-Intel F3b): conectar, consultar Wallet, desconectar.

Mesmo comportamento da tela Tk ``evetimer/ui/esi_accounts.py``: login EVE SSO
no navegador (PKCE), credenciais no cofre do sistema (keyring), Wallet só
leitura e nunca altera o cronômetro. Chamadas de rede rodam numa thread; o
resultado volta pela agenda Qt.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from evetimer.config.storage import _load_config, update_config
from evetimer.services import esi_auth, esi_wallet
from evetimer.services.dashboard_model import DEFAULT_CLIENT_ID
from evetimer.services.esi_finance import format_wallet_report, summarize_wallet

from . import palette as P
from .qt_host import QtScheduleMixin

POLL_MS = 100
MAX_PAGES = 3          # mesmo limite do Tk: preserva a ESI e mantém a leitura previsível
INTRO = "ESI é somente leitura: o cronômetro não é alterado."


def fetch_journal(client_id: str, character_id: int, name: str,
                  get_journal: Callable = esi_wallet.get_wallet_journal) -> dict:
    first = get_journal(client_id, character_id, page=1)
    rows = list(first["rows"])
    count = min(MAX_PAGES, max(1, int(first["pages"])))
    sources = [first["source"]]
    for page in range(2, count + 1):
        result = get_journal(client_id, character_id, page=page)
        rows.extend(result["rows"])
        sources.append(result["source"])
    return {"rows": rows, "pages_fetched": count, "pages_total": first["pages"],
            "sources": sources, "expires": first["expires"], "character": name}


def journal_report(result: dict) -> tuple[str, str]:
    """(texto do detalhe, linha de status) iguais aos do Tk."""
    summary = summarize_wallet(result["rows"])
    lines = [format_wallet_report(summary, result["character"], result["pages_fetched"])]
    if result["pages_fetched"] < result["pages_total"]:
        lines.append(f"\nATENÇÃO: apenas {result['pages_fetched']} de {result['pages_total']} "
                     "páginas consultadas. Os totais são parciais.")
    if result["sources"]:
        lines.append("\nFonte da leitura: " + ", ".join(result["sources"]))
    lines.append("Cache ESI até: " + time.strftime("%d/%m/%Y %H:%M:%S",
                                                   time.localtime(result["expires"])))
    status = (f"Wallet de {result['character']}: {summary['payout_count']} payout(s), "
              f"{summary['tax_count']} lançamento(s) de imposto separado(s). "
              "Créditos ESI já líquidos; cronômetro intacto.")
    return "\n".join(lines), status


class EsiAccountsDialog(QtScheduleMixin, QDialog):
    """Janela Contas ESI. ``changed`` avisa o dashboard para reler a Fleet."""

    changed = Signal()

    def __init__(self, current_character: str | None = None, parent: QWidget | None = None,
                 *, login: Callable = esi_auth.browser_login,
                 accounts: Callable = esi_auth.list_characters,
                 disconnect: Callable = esi_auth.disconnect_character,
                 get_journal: Callable = esi_wallet.get_wallet_journal,
                 confirm: Callable[[str], bool] | None = None) -> None:
        QDialog.__init__(self, parent)
        self._init_schedule()
        self.current = current_character
        self._login, self._accounts, self._disconnect = login, accounts, disconnect
        self._get_journal = get_journal
        self._confirm = confirm or self._ask
        self._tasks: queue.Queue = queue.Queue()
        self.busy = False
        self.accounts: list[dict] = []
        self.setWindowTitle("ESS-Intel · Contas ESI")
        self.resize(820, 620)
        self.setMinimumSize(680, 500)
        self._build()
        self.reload_accounts()
        QShortcut(QKeySequence("Esc"), self, activated=self.close)

    # --- construção -------------------------------------------------------
    def _build(self) -> None:
        # O QMessageBox de confirmação nasce filho deste diálogo: sem regras
        # próprias ele herdava só o fundo escuro e mantinha o texto escuro da
        # paleta do QApplication.
        self.setStyleSheet(
            f"QDialog{{background:{P.BG}}}"
            f"QMessageBox QLabel{{color:{P.TEXT};}}"
            f"QMessageBox QPushButton{{background:{P.BUTTON};color:{P.TEXT};"
            f"border:1px solid {P.BUTTON_BORDER};border-radius:4px;"
            f"padding:4px 12px;}}"
            f"QMessageBox QPushButton:hover,QMessageBox QPushButton:focus{{"
            f"border-color:{P.SYNC};}}")
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(12)
        title = QLabel("Contas ESI")
        title.setFont(P.font(P.TITLE_FONT, 22, 700))
        title.setStyleSheet(f"color:{P.TITLE}")
        hint = QLabel("EVE SSO · autorização mínima: esi-wallet.read_character_wallet.v1")
        hint.setStyleSheet(f"color:{P.MUTED};font-size:12px")
        box.addWidget(title)
        box.addWidget(hint)

        row = QHBoxLayout()
        label = QLabel("Client ID:")
        label.setStyleSheet(f"color:{P.TEXT}")
        cfg = _load_config()
        self.client = QLineEdit(str(cfg.get("esi_client_id", DEFAULT_CLIENT_ID)))
        self.client.setStyleSheet(f"QLineEdit{{background:{P.PANEL};color:{P.TEXT};"
                                  f"border:1px solid {P.CONTROL_BORDER};"
                                  f"border-radius:6px;padding:6px}}"
                                  f"QLineEdit:focus{{border-color:{P.SYNC}}}")
        row.addWidget(label)
        row.addWidget(self.client, 1)
        box.addLayout(row)

        panel = f"background:{P.PANEL};color:{P.TEXT};" \
                f"border:1px solid {P.CONTROL_BORDER};border-radius:8px;padding:6px"
        self.listing = QListWidget()
        self.listing.setMaximumHeight(170)
        self.listing.setStyleSheet(f"QListWidget{{{panel}}}"
                                   f"QListWidget:focus{{border-color:{P.SYNC}}}"
                                   f"QListWidget::item:selected{{background:{P.BUTTON};"
                                   f"color:{P.TITLE}}}")
        box.addWidget(self.listing)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setFont(P.font(P.MONO_FONT, 12))
        self.detail.setStyleSheet(f"QPlainTextEdit{{{panel}}}")
        box.addWidget(self.detail, 1)

        buttons = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for key, text, slot in (("connect", "Conectar personagem", self.connect_character),
                                ("journal", "Consultar Wallet", self.query_wallet),
                                ("disconnect", "Desconectar", self.disconnect_character),
                                ("close", "Fechar", self.close)):
            btn = QPushButton(text)
            btn.setFixedHeight(36)
            btn.setFont(P.font(P.TEXT_FONT, 13, 600))
            btn.setStyleSheet(
                f"QPushButton{{border-radius:6px;padding:0 14px;"
                f"border:1px solid {P.BUTTON_BORDER};background:{P.BUTTON};color:{P.TEXT}}}"
                f"QPushButton:hover{{border-color:{P.SYNC}}}"
                f"QPushButton:disabled{{color:{P.LABEL}}}")
            btn.clicked.connect(slot)
            self.buttons[key] = btn
            buttons.addWidget(btn)
        buttons.addStretch(1)
        box.addLayout(buttons)
        self.status = QLabel(INTRO)
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color:{P.MUTED};font-size:13px")
        box.addWidget(self.status)

    # --- lista ------------------------------------------------------------
    def reload_accounts(self) -> None:
        self.accounts = list(self._accounts())
        self.listing.clear()
        for item in self.accounts:
            active = self.current and item["name"].casefold() == self.current.casefold()
            self.listing.addItem(f"{item['name']} · ID {item['character_id']}"
                                 + (" · Gamelog ativo" if active else ""))

    def selected(self) -> dict | None:
        row = self.listing.currentRow()
        return self.accounts[row] if 0 <= row < len(self.accounts) else None

    # --- tarefas em thread ------------------------------------------------
    def _run(self, fn: Callable, done: Callable) -> bool:
        if self.busy or self._schedule_closed:
            return False
        self.busy = True
        for key in ("connect", "journal", "disconnect"):
            self.buttons[key].setEnabled(False)
        tasks = self._tasks

        def worker() -> None:
            try:
                tasks.put((done, fn(), None))
            except Exception as exc:   # vira texto de status, nunca derruba a janela
                tasks.put((done, None, str(exc) or type(exc).__name__))

        threading.Thread(target=worker, daemon=True).start()
        self.after(POLL_MS, self._poll)
        return True

    def _poll(self) -> None:
        try:
            done, result, error = self._tasks.get_nowait()
        except queue.Empty:
            self.after(POLL_MS, self._poll)
            return
        self.busy = False
        for key in ("connect", "journal", "disconnect"):
            self.buttons[key].setEnabled(True)
        if error:
            self.status.setText("Erro: " + error)
        else:
            done(result)

    # --- ações ------------------------------------------------------------
    def connect_character(self) -> None:
        client_id = self.client.text().strip()
        if not client_id:
            self.status.setText("Informe o Client ID registrado no portal CCP.")
            return
        update_config(esi_client_id=client_id)

        def completed(identity: dict) -> None:
            self.reload_accounts()
            self.changed.emit()
            self.status.setText(f"Conectado: {identity['name']} · "
                                f"Character ID {identity['character_id']}")
            self.detail.setPlainText("Autorização guardada no cofre de credenciais do sistema.\n"
                                     "O programa NÃO altera Reload/F8/F9 nem o cronômetro.")

        if self._run(lambda: self._login(client_id), completed):
            self.status.setText("Navegador EVE SSO aberto; conclua a autorização.")

    def query_wallet(self) -> None:
        item = self.selected()
        client_id = self.client.text().strip()
        if item is None:
            self.status.setText("Selecione um personagem conectado.")
            return
        if not client_id:
            self.status.setText("Configure o Client ID da aplicação.")
            return
        cid, name, get = item["character_id"], item["name"], self._get_journal

        def completed(result: dict) -> None:
            text, status = journal_report(result)
            self.detail.setPlainText(text)
            self.status.setText(status)

        if self._run(lambda: fetch_journal(client_id, cid, name, get), completed):
            self.status.setText("Consultando Wallet ESI (somente leitura; respeitando cache)…")

    def disconnect_character(self) -> None:
        item = self.selected()
        if item is None:
            self.status.setText("Selecione um personagem.")
            return
        if not self._confirm(item["name"]):
            return
        cid = item["character_id"]

        def completed(_result) -> None:
            esi_wallet.forget_cached_character(cid)
            self.reload_accounts()
            self.changed.emit()
            self.detail.setPlainText("")
            self.status.setText("Credenciais locais removidas. Para revogar no servidor CCP, "
                                "use o portal EVE.")

        self._run(lambda: self._disconnect(cid), completed)

    def _confirmation(self, name: str) -> QMessageBox:
        """Caixa Sim/Não em português (o Qt sem tradutor usaria Yes/No)."""
        box = QMessageBox(
            QMessageBox.Icon.Question,
            "Desconectar ESI",
            f"Excluir as credenciais locais de {name}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        box.button(QMessageBox.StandardButton.Yes).setText("Sim")
        box.button(QMessageBox.StandardButton.No).setText("Não")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box

    def _ask(self, name: str) -> bool:
        box = self._confirmation(name)
        try:
            return box.exec() == QMessageBox.StandardButton.Yes
        finally:
            # Sem isto a caixa fica pendurada no diálogo (ela é filha dele) e
            # cada desconexão acumula mais um QMessageBox na árvore.
            box.deleteLater()

    def closeEvent(self, event) -> None:  # noqa: N802
        # Um login em andamento segue até o tempo limite do SSO; o resultado é descartado.
        # deleteLater: o widget morre na thread da interface. Sem isso, o ciclo
        # janela↔closures pode ser coletado pelo GC numa thread de trabalho (segfault).
        self._close_schedule()
        super().closeEvent(event)
        self.deleteLater()

