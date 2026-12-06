"""Contas ESI em Qt com SSO, cofre e Wallet falsos (nada de rede)."""

from __future__ import annotations

import time

import pytest
import shiboken6
from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QMessageBox

from ess_intel import esi_accounts as ea
from ess_intel import palette as P

ACCOUNTS = [{"character_id": 11, "name": "Alfa"}, {"character_id": 22, "name": "Beta"}]


def _luminance(color: QColor) -> float:
    def channel(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return (0.2126 * channel(color.red()) + 0.7152 * channel(color.green())
            + 0.0722 * channel(color.blue()))


def _contrast(a: QColor, b: QColor) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def wait_until(qapp, cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def journal(pages=1):
    def get(client_id, cid, page=1):
        return {"rows": [{"ref_type": "bounty_prizes", "amount": 1_000_000.0,
                          "date": "2026-12-05T03:00:00Z", "id": page}],
                "pages": pages, "source": f"rede p{page}", "expires": 0}
    return get


def dialog(**kw):
    store = list(ACCOUNTS)
    kw.setdefault("accounts", lambda: list(store))
    kw.setdefault("get_journal", journal())
    return ea.EsiAccountsDialog("beta", **kw), store


def test_lists_accounts_and_marks_active(qapp):
    dlg, _ = dialog()
    assert [dlg.listing.item(i).text() for i in range(2)] == [
        "Alfa · ID 11", "Beta · ID 22 · Gamelog ativo"]
    dlg.close()


def test_disconnect_confirmation_buttons_are_in_portuguese(qapp):
    dlg, _ = dialog()
    box = dlg._confirmation("Alfa")
    try:
        assert box.button(QMessageBox.StandardButton.Yes).text() == "Sim"
        assert box.button(QMessageBox.StandardButton.No).text() == "Não"
        assert box.defaultButton() is box.button(QMessageBox.StandardButton.No)
    finally:
        box.deleteLater()
        dlg.close()


@pytest.mark.parametrize("answer,expected", [("yes", True), ("no", False), ("close", False)])
def test_confirmation_answers_and_discards_the_box(qapp, answer, expected):
    """Sim autoriza; Não e fechar cancelam; a caixa não fica filha do diálogo."""
    dlg, _ = dialog()
    boxes = []

    def act():
        box = qapp.activeModalWidget()
        assert isinstance(box, QMessageBox)
        boxes.append(box)
        if answer == "close":
            box.close()
        else:
            button = (QMessageBox.StandardButton.Yes if answer == "yes"
                      else QMessageBox.StandardButton.No)
            box.button(button).click()

    QTimer.singleShot(0, act)
    assert dlg._ask("Alfa") is expected
    QTest.qWait(10)
    qapp.processEvents()
    assert len(boxes) == 1 and not shiboken6.isValid(boxes[0])
    assert dlg.findChildren(QMessageBox) == []
    dlg.close()


def test_connect_saves_client_and_reloads(qapp, monkeypatch):
    saved = {}
    monkeypatch.setattr(ea, "update_config", lambda **kw: saved.update(kw))
    dlg, store = dialog(login=lambda cid: store.append({"character_id": 33, "name": "Gama"})
                        or {"character_id": 33, "name": "Gama"})
    changed = []
    dlg.changed.connect(lambda: changed.append(1))
    dlg.client.setText("  abc  ")
    dlg.connect_character()
    assert saved == {"esi_client_id": "abc"}
    assert wait_until(qapp, lambda: not dlg.busy)
    assert dlg.listing.count() == 3 and changed == [1]
    assert dlg.status.text() == "Conectado: Gama · Character ID 33"
    dlg.close()


def test_login_error_becomes_status(qapp, monkeypatch):
    monkeypatch.setattr(ea, "update_config", lambda **kw: None)

    def fail(_cid):
        raise TimeoutError("SSO expirou")
    dlg, _ = dialog(login=fail)
    dlg.connect_character()
    assert not dlg.buttons["connect"].isEnabled()
    assert wait_until(qapp, lambda: not dlg.busy)
    assert dlg.status.text() == "Erro: SSO expirou"
    assert dlg.buttons["connect"].isEnabled()
    dlg.close()


def test_wallet_needs_selection_then_reports(qapp):
    dlg, _ = dialog(get_journal=journal(pages=5))
    dlg.query_wallet()
    assert dlg.status.text() == "Selecione um personagem conectado."
    dlg.listing.setCurrentRow(0)
    dlg.query_wallet()
    assert wait_until(qapp, lambda: not dlg.busy)
    text = dlg.detail.toPlainText()
    assert "apenas 3 de 5 páginas" in text and "rede p1, rede p2, rede p3" in text
    assert dlg.status.text().startswith("Wallet de Alfa: ")
    dlg.close()


def test_disconnect_asks_and_forgets(qapp, monkeypatch):
    forgot = []
    monkeypatch.setattr(ea.esi_wallet, "forget_cached_character", forgot.append)
    answers = [False, True]
    dlg, store = dialog(confirm=lambda _name: answers.pop(0),
                        disconnect=lambda cid: store.remove(next(a for a in store
                                                                 if a["character_id"] == cid)))
    dlg.listing.setCurrentRow(1)
    dlg.disconnect_character()             # recusou: nada muda
    assert not dlg.busy and dlg.listing.count() == 2
    dlg.disconnect_character()
    assert wait_until(qapp, lambda: not dlg.busy)
    assert forgot == [22] and dlg.listing.count() == 1
    assert dlg.status.text().startswith("Credenciais locais removidas")
    dlg.close()


def test_confirm_message_box_text_is_legible_in_dark_theme(qapp):
    """A confirmação herda o tema do diálogo, não a paleta clara do app."""
    P.apply_theme("escuro")
    dlg, _ = dialog()
    dlg.show()
    box = QMessageBox(dlg)
    box.setText("Excluir as credenciais locais de Alfa?")
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.show()
    qapp.processEvents()
    QTest.qWait(50)
    qapp.processEvents()
    try:
        label = next(label for label in box.findChildren(QLabel) if label.text())
        rect = QRect(label.mapTo(box, QPoint(0, 0)), label.size())
        image = box.grab().toImage()
        background = QColor(P.BG)
        best = max(_contrast(image.pixelColor(x, y), background)
                   for y in range(rect.top(), rect.bottom() + 1)
                   for x in range(rect.left(), rect.right() + 1))
        assert best >= 4.5
    finally:
        box.close()
        dlg.close()


def test_closed_dialog_ignores_late_result(qapp, monkeypatch):
    monkeypatch.setattr(ea, "update_config", lambda **kw: None)
    import threading
    gate = threading.Event()
    dlg, _ = dialog(login=lambda _cid: gate.wait(2) and {"character_id": 1, "name": "X"})
    dlg.client.setText("abc")
    changed = []
    dlg.changed.connect(lambda: changed.append(1))
    dlg.connect_character()
    dlg.close()
    gate.set()
    QTest.qWait(250)
    qapp.processEvents()
    assert changed == [] and not shiboken6.isValid(dlg)   # destruído na thread da interface
