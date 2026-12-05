"""Contas ESI em Qt com SSO, cofre e Wallet falsos (nada de rede)."""

from __future__ import annotations

import time

import shiboken6
from PySide6.QtTest import QTest

from ess_intel import esi_accounts as ea

ACCOUNTS = [{"character_id": 11, "name": "Alfa"}, {"character_id": 22, "name": "Beta"}]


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
