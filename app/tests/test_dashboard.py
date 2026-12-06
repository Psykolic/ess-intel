"""F3: janela principal e Dashboard em Qt (dados falsos, mesmo serviço do Tk)."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from ess_intel import __version__
from ess_intel import palette as P
from ess_intel.dashboard_page import EMPTY_TEXT, DashboardPage
from ess_intel.main_window import MainWindow

NOW = datetime(2026, 12, 5, 4, 0, 0)


def raw_for(hours, members=None):
    stats = []
    members = [{"character_id": 1, "name": "Alfa", "missing": False},
               {"character_id": 2, "name": "Beta", "missing": True}] if members is None else members
    for m in members:
        if m["missing"]:
            stats.append({"character_id": m["character_id"], "name": m["name"],
                          "error": "log não encontrado", "total_isk": 0})
            continue
        per_min = {NOW - timedelta(minutes=k): 1_000_000 for k in (3, 30, 50)}
        stats.append({"character_id": m["character_id"], "name": m["name"], "error": None,
                      "total_isk": 3_000_000, "isk_per_hour": 3_000_000, "isk_per_min": 50_000,
                      "duration_s": 3600, "kill_events": 3, "bounty_isk_per_minute": per_min,
                      "session_start": min(per_min), "session_end": max(per_min)})
    wallets = {1: {"status": "ok", "summary": {"wallet_credit": 1_620_000, "payout_count": 1}},
               2: {"status": "indisponível", "summary": None}}
    return {"hours": hours, "since": NOW - timedelta(hours=hours) if hours else None,
            "now": NOW, "members": members, "stats": stats,
            "wallets": wallets if members else {}, "history": False, "index": None,
            "index_info": None}


@pytest.fixture(autouse=True)
def no_bridge(monkeypatch):
    monkeypatch.setattr("ess_intel.dashboard_page.read_bridge", lambda: ("ao_vivo", [], None))


@pytest.fixture
def no_save(monkeypatch):
    saved = {}
    monkeypatch.setattr("ess_intel.dashboard_page.update_config", lambda **kw: saved.update(kw))
    return saved


def wait_until(qapp, cond, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def fake_collect(calls=None, delay=None):
    def collect(hours, name, log, index=None, progress=None):
        if calls is not None:
            calls.append(hours)
        if delay:
            delay(hours)
        return raw_for(hours)
    return collect


def test_page_shows_cards_table_chart_and_chips(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    chips = []
    page.chips_changed.connect(chips.append)
    page.resize(1240, 800)
    page.show()
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    assert page.cards["received"].value.text() == "1.62 M"
    assert page.cards["wallet"].value.text() == "1.62 M"
    assert page.table.rowCount() == 2                     # Alfa + Fleet (Beta sem Gamelog)
    assert page.table.item(1, 0).text() == "Fleet"
    assert page.table.item(0, 4).text() == "1.62 M"
    assert "Beta" in page.notice.text() and "clique" not in page.notice.text()
    assert len(page.chart.bins) == 4 and page.chart.bins[-1][2]
    assert chips[-1]["gamelog"] == ("parcial", "Gamelog 1/2")
    assert chips[-1]["wallet"] == ("parcial", "Wallet ESI 1/2")
    assert chips[-1]["intel"][0] == "ok"
    assert page.footer.text().startswith("Atualizado ")
    page.close_page()


def test_empty_state_explains_esi(qapp):
    def collect(hours, name, log, index=None, progress=None):
        return raw_for(hours, members=[])
    page = DashboardPage(hours=1, collect=collect)
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    assert EMPTY_TEXT in page.notice.text()
    assert "Contas ESI" in EMPTY_TEXT and "8.3" not in EMPTY_TEXT   # botão do app novo
    assert page.cards["wallet"].value.text() == "—"
    assert page.table.rowCount() == 0
    page.close_page()


def test_period_change_mid_load_keeps_only_latest(qapp, no_save):
    gate = threading.Event()
    calls = []

    def slow_first(hours):
        if hours == 1:
            gate.wait(2)

    page = DashboardPage(hours=1, collect=fake_collect(calls, slow_first))
    page.refresh()
    page.set_period(6)            # pedido durante a leitura: fica pendente
    assert no_save == {"dashboard_hours": 6}
    gate.set()
    assert wait_until(qapp, lambda: page.last is not None and not page.loading
                      and calls == [1, 6])
    assert page.subtitle.text().startswith("Período: 6h")
    assert page.period_buttons[6].isChecked() and not page.period_buttons[1].isChecked()
    page.close_page()


def test_copy_report_puts_same_text_on_clipboard(qapp):
    from PySide6.QtWidgets import QApplication

    from evetimer.services.report import cycle_report

    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.copy_report()
    raw = page._last_raw[0]
    assert QApplication.clipboard().text() == cycle_report(raw["stats"],
                                                           window_label="1 h")
    assert page.footer.text() == "Relatório copiado para a área de transferência"
    page.close_page()


def test_copy_report_labels_period_of_shown_data(qapp):
    """Período trocado e leitura nova ainda não chegou: o rótulo é o dos números exibidos."""
    from PySide6.QtWidgets import QApplication

    from evetimer.services.report import cycle_report

    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.hours = 6                       # botão 6h clicado, leitura de 6 h pendente
    page.copy_report()
    raw = page._last_raw[0]
    assert QApplication.clipboard().text() == cycle_report(raw["stats"],
                                                           window_label="1 h")
    page.close_page()


def test_export_csv_writes_stats_of_last_read(qapp, monkeypatch):
    calls = []

    def fake_export(stats):
        calls.append(stats)
        return "/tmp/x.csv"

    monkeypatch.setattr("ess_intel.dashboard_page.history.export_csv", fake_export)
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.export_csv()
    assert page.footer.text() == "CSV salvo em /tmp/x.csv"
    assert calls == [page._last_raw[0]["stats"]]
    page.close_page()


def test_export_before_load_says_no_data(qapp, monkeypatch):
    calls = []
    monkeypatch.setattr("ess_intel.dashboard_page.history.export_csv",
                        lambda stats: calls.append(stats))
    page = DashboardPage(hours=1, collect=fake_collect())
    page.export_csv()
    assert page.footer.text() == "Exportar CSV: sem dados"
    assert calls == []
    page.close_page()


def test_export_csv_oserror_goes_to_footer(qapp, monkeypatch):
    def fail(_stats):
        raise OSError("disco cheio")

    monkeypatch.setattr("ess_intel.dashboard_page.history.export_csv", fail)
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.export_csv()
    assert page.footer.text() == "Exportar CSV falhou: disco cheio"
    page.close_page()


def test_closed_page_paints_nothing(qapp):
    gate = threading.Event()
    page = DashboardPage(hours=1, collect=fake_collect(delay=lambda _h: gate.wait(2)))
    page.refresh()
    page.close_page()
    gate.set()
    QTest.qWait(200)
    qapp.processEvents()
    assert page.last is None
    assert page._pending_after() == 0


def test_minimum_size_wraps_cards(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.resize(800, 560)
    page.show()
    qapp.processEvents()
    assert page._cards_columns == 2
    page.resize(1240, 800)
    qapp.processEvents()
    assert page._cards_columns == 4
    page.close_page()


def _overflowing(window):
    """Widgets visíveis cuja borda direita passa da largura da janela."""
    from PySide6.QtWidgets import QWidget
    out = []
    for w in window.findChildren(QWidget):
        if not w.isVisibleTo(window) or w.width() <= 0:
            continue
        right = w.mapTo(window, w.rect().topRight()).x()
        if right >= window.width():
            out.append((type(w).__name__, w.objectName(), getattr(w, "text", lambda: "")(), right))
    return out


ALL_CHIPS = {"gamelog": ("ok", "Gamelog 2/2"), "wallet": ("parcial", "Wallet ESI 1/2"),
             "intel": ("ok", "Intel ao vivo")}


def test_main_window_fits_minimum_width(qapp):
    window = MainWindow(collect=fake_collect())
    window.resize(800, 560)
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.set_chips(ALL_CHIPS)
    window.resize(800, 560)
    qapp.processEvents()
    assert window.width() == 800
    assert _overflowing(window) == []
    assert not any(chip.isVisible() for chip in window.chips.values())
    window.resize(1240, 860)
    qapp.processEvents()
    assert all(chip.isVisible() for chip in window.chips.values())
    assert _overflowing(window) == []
    window.shutdown()


def test_hidden_chips_come_back_with_latest_state(qapp):
    window = MainWindow(collect=fake_collect())
    window.resize(800, 560)
    window.show()
    window.set_chips(ALL_CHIPS)
    window.set_chips({"gamelog": ("ok", "Gamelog 1/1")})
    window.resize(1240, 860)
    qapp.processEvents()
    assert window.chips["gamelog"].isVisible()
    assert not window.chips["wallet"].isVisible() and not window.chips["intel"].isVisible()
    window.shutdown()


def test_main_window_opens_once_and_close_only_hides(qapp):
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    first_page = window.dashboard
    window.open()
    assert window.dashboard is first_page
    closed = []
    window.closed.connect(lambda: closed.append(1))
    window.close()
    assert closed == [1] and not window.isVisible()
    assert window.tabs["dashboard"].isEnabled()
    assert window.tabs["intel"].isEnabled() and "config" not in window.tabs
    window.shutdown()


def test_header_shows_release_version(qapp):
    """A candidata 9.0.0 aparece no cabeçalho, sem o sufixo de desenvolvimento."""
    assert __version__ == "9.0.0"
    window = MainWindow(collect=fake_collect())
    labels = [label.text() for label in window.findChildren(QLabel)]
    assert "9.0.0" in labels
    window.shutdown()


def test_theme_switch_rebuilds_and_keeps_data(qapp):
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    P.apply_theme("escuro")
    window.apply_theme()
    assert window.dashboard.cards["received"].value.text() == "1.62 M"
    card = window.dashboard.cards["received"]
    assert P.THEMES["escuro"]["PANEL"].lower() in card.styleSheet().lower()
    window.shutdown()


def test_main_keeps_running_after_dashboard_closes(qapp, monkeypatch):
    from PySide6.QtWidgets import QApplication

    import ess_intel.__main__ as entry
    from ess_intel.timer_window import TimerWindow

    monkeypatch.setattr(QApplication, "__new__", lambda cls, *a, **k: qapp)
    monkeypatch.setattr(QApplication, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr("evetimer.services.timer_engine.read_bridge", lambda: ("off", [], None))
    monkeypatch.setattr("ess_intel.dashboard_page.dm.collect", fake_collect())
    events = []

    def timer_window():
        return next(w for w in qapp.topLevelWidgets() if isinstance(w, TimerWindow))

    def step1():
        timer_window()._open_dashboard()
        QTimer.singleShot(300, step2)

    def step2():
        main = next(w for w in qapp.topLevelWidgets() if isinstance(w, MainWindow))
        events.append(main.isVisible())
        main.close()
        QTimer.singleShot(300, step3)

    def step3():
        events.append(timer_window().isVisible())
        timer_window().close()

    QTimer.singleShot(100, step1)
    assert entry.main(["--sem-personagem"]) == 0
    assert events == [True, True]


def _detail_titles(page, index):
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in page.details_tabs.widget(index).findChildren(QLabel)]


def _selector_buttons(page):
    """Botões do seletor dos Detalhes na ordem em que aparecem."""
    layout = page.detail_selector_layout
    return [layout.itemAt(i).widget() for i in range(layout.count())
            if layout.itemAt(i).widget() is not None]


def test_details_tabs_and_selector_follow_stats(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    assert [page.details_tabs.tabText(i) for i in range(page.details_tabs.count())] == [
        "Economia", "Wallet ESI", "Combate"]
    assert [btn.text() for btn in page.detail_buttons.values()] == ["Fleet", "Alfa", "Beta"]
    assert page.detail_buttons[None].isChecked()
    assert page.detail_selection is None
    assert any(title.endswith("ECONOMIA DA FLEET")
               for title in _detail_titles(page, 0))
    page.close_page()


def test_clicking_member_fills_wallet_tab(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.detail_buttons[1].click()
    assert page.detail_selection == 1 and page.detail_buttons[1].isChecked()
    assert any(title.endswith("WALLET ESI · POR PERSONAGEM")
               for title in _detail_titles(page, 1))
    page.close_page()


def test_new_read_without_selected_member_returns_to_fleet(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    page.detail_buttons[2].click()
    assert page.detail_selection == 2
    only_alfa = [{"character_id": 1, "name": "Alfa", "missing": False}]
    page.show_data(raw_for(1, members=only_alfa), None)
    assert page.detail_selection is None
    assert page.detail_buttons[None].isChecked()
    assert [btn.text() for btn in page.detail_buttons.values()] == ["Fleet", "Alfa"]
    page.close_page()


def test_dark_theme_live_value_uses_confirmed_color(qapp):
    P.apply_theme("escuro")
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    from PySide6.QtWidgets import QLabel

    labels = page.details_tabs.widget(0).findChildren(QLabel)
    confirmed = P.THEMES["escuro"]["CONFIRMED"].lower()
    assert any(confirmed in label.styleSheet().lower() for label in labels)
    page.close_page()


def test_theme_switch_keeps_details_and_returns_to_fleet(qapp):
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.dashboard.detail_buttons[1].click()
    assert window.dashboard.detail_selection == 1
    P.apply_theme("escuro")
    window.apply_theme()
    page = window.dashboard
    assert [page.details_tabs.tabText(i) for i in range(page.details_tabs.count())] == [
        "Economia", "Wallet ESI", "Combate"]
    assert page.detail_selection is None and page.detail_buttons[None].isChecked()
    assert any(title.endswith("ECONOMIA DA FLEET") for title in _detail_titles(page, 0))
    window.shutdown()


def test_detail_label_keeps_one_line_at_1240(qapp):
    from PySide6.QtWidgets import QLabel

    page = DashboardPage(hours=1, collect=fake_collect())
    page.resize(1240, 800)
    page.show()
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    QTest.qWait(50)
    qapp.processEvents()
    labels = [label for label in page.details_tabs.widget(0).findChildren(QLabel)
              if label.text() == "= RECEBIDO LÍQUIDO · 54%"]
    assert len(labels) == 1
    label = labels[0]
    assert label.height() < 1.6 * label.fontMetrics().height()
    page.close_page()


def test_details_tabs_follow_theme_palette(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    assert P.PANEL.lower() in page.details_tabs.styleSheet().lower()
    page.close_page()

    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    P.apply_theme("escuro")
    window.apply_theme()
    dark_panel = P.THEMES["escuro"]["PANEL"].lower()
    assert dark_panel in window.dashboard.details_tabs.styleSheet().lower()
    window.shutdown()


def test_missing_log_member_button_warns(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    hostile = P.HOSTILE.lower()
    beta, alfa = page.detail_buttons[2], page.detail_buttons[1]
    assert hostile in beta.styleSheet().lower()
    assert beta.toolTip() == "log não encontrado"
    assert hostile not in alfa.styleSheet().lower()
    page.close_page()


def _stays_on_top(window):
    return bool(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)


def test_on_top_button_starts_off_and_persists_each_click(qapp):
    from evetimer.config.storage import _load_config, update_config

    update_config(main_window_on_top=False)
    window = MainWindow(collect=fake_collect())
    btn = window.on_top_btn
    assert not btn.isChecked() and not _stays_on_top(window)
    assert btn.toolTip() == "Manter a janela principal sempre por cima das outras"
    assert btn.height() == 32
    assert window.esi_btn.parentWidget().layout().indexOf(btn) < \
        window.esi_btn.parentWidget().layout().indexOf(window.esi_btn)
    btn.click()
    assert btn.isChecked() and _stays_on_top(window)
    assert _load_config().get("main_window_on_top") is True
    style = btn.styleSheet().lower()
    assert P.SYNC.lower() in style and P.TITLE.lower() in style
    btn.click()
    assert not btn.isChecked() and not _stays_on_top(window)
    assert _load_config().get("main_window_on_top") is False
    window.shutdown()


def test_saved_on_top_reopens_flagged_and_checked(qapp):
    from evetimer.config.storage import update_config

    update_config(main_window_on_top=False)
    first = MainWindow(collect=fake_collect())
    first.on_top_btn.click()
    assert _stays_on_top(first)
    again = MainWindow(collect=fake_collect())
    assert again.on_top_btn.isChecked() and _stays_on_top(again)
    again.on_top_btn.click()                        # devolve o padrão dos testes
    assert not _stays_on_top(again)
    first.on_top_btn.click()
    first.shutdown()
    again.shutdown()


def test_theme_switch_keeps_on_top_state(qapp):
    from evetimer.config.storage import update_config

    update_config(main_window_on_top=False)
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.on_top_btn.click()
    assert _stays_on_top(window)
    P.apply_theme("escuro")
    window.apply_theme()
    assert window.on_top_btn.isChecked() and _stays_on_top(window)
    window.on_top_btn.click()                       # devolve o padrão dos testes
    P.apply_theme(P.DEFAULT_THEME)
    window.shutdown()


def test_esi_button_opens_single_dialog(qapp, monkeypatch):
    import shiboken6

    monkeypatch.setattr("ess_intel.esi_accounts.esi_auth.list_characters", lambda: [])
    window = MainWindow(collect=fake_collect())
    window.open_esi_accounts()
    first = window.esi_dialog
    window.open_esi_accounts()
    assert window.esi_dialog is first
    first.close()
    qapp.processEvents()
    QTest.qWait(20)
    assert not shiboken6.isValid(first)
    window.open_esi_accounts()
    assert window.esi_dialog is not first
    window.esi_dialog.close()
    window.shutdown()


def test_heatmap_has_one_row_per_valid_stat(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    grid = page.heatmap.grid
    assert [row["name"] for row in grid["rows"]] == ["Alfa"]
    assert len(grid["rows"][0]["counts"]) == 61       # 1 h em buckets de 60 s
    page.close_page()


def test_heatmap_cell_tooltip_reports_bounty_entries(qapp):
    raw = raw_for(1)
    raw["stats"][0]["bounty_timestamps"] = [NOW - timedelta(minutes=30)]
    page = DashboardPage(hours=1, collect=fake_collect())
    page.resize(1240, 800)
    page.show()
    page.show_data(raw)
    qapp.processEvents()
    bucket_s = page.heatmap.grid["bucket_s"]
    bucket = int((NOW - timedelta(minutes=30) - raw["since"]).total_seconds() // bucket_s)
    tip = page.heatmap.cell_tooltip(0, bucket)
    assert tip.startswith("Alfa\n")
    assert "1 entradas de bounty" in tip
    label_w, _chart_w, _n, bw = page.heatmap._geometry()
    point = QPointF(label_w + (bucket + 0.5) * bw, page.heatmap.TOP + 5)
    event = QMouseEvent(QEvent.Type.MouseMove, point, point,
                        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier)
    page.heatmap.mouseMoveEvent(event)
    assert "entradas de bounty" in page.heatmap.toolTip()
    page.close_page()


def test_heatmap_without_valid_stats_shows_short_message(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.show_data(raw_for(1, members=[]))
    assert page.heatmap.grid is None
    assert page.heatmap.visible_message() == "Sem atividade no periodo."
    page.close_page()


def test_heatmap_empty_cell_uses_active_theme_track(qapp):
    P.apply_theme("escuro")
    page = DashboardPage(hours=1, collect=fake_collect())
    page.show_data(raw_for(1))
    assert page.heatmap.cell_color(0).name().lower() == P.THEMES["escuro"]["TRACK"].lower()
    page.close_page()


def test_add_member_button_follows_characters_and_keeps_fleet(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.refresh()
    assert wait_until(qapp, lambda: page.last is not None)
    texts = [btn.text() for btn in _selector_buttons(page)]
    assert texts == ["Fleet", "Alfa", "Beta", "+ Adicionar personagem"]
    btn = page.add_member_button
    assert not btn.isCheckable()
    assert btn.toolTip() == "Autorize o personagem na ESI (Contas ESI) para ele entrar na Fleet"
    btn.click()
    assert page.detail_selection is None
    assert page.detail_buttons[None].isChecked()
    page.close_page()


def test_add_member_button_emits_request_once(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.show_data(raw_for(1))
    emitted = []
    page.add_member_requested.connect(lambda: emitted.append(1))
    page.add_member_button.click()
    assert emitted == [1]
    page.close_page()


def test_add_member_button_opens_esi_accounts_once(qapp, monkeypatch):
    from ess_intel.esi_accounts import EsiAccountsDialog

    monkeypatch.setattr("ess_intel.esi_accounts.esi_auth.list_characters", lambda: [])
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.dashboard.add_member_button.click()
    first = window.esi_dialog
    assert isinstance(first, EsiAccountsDialog)
    window.dashboard.add_member_button.click()
    assert window.esi_dialog is first
    window.esi_dialog.close()
    window.shutdown()


def test_add_member_button_after_theme_switch_still_opens_esi(qapp, monkeypatch):
    monkeypatch.setattr("ess_intel.esi_accounts.esi_auth.list_characters", lambda: [])
    window = MainWindow(collect=fake_collect())
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    P.apply_theme("escuro")
    window.apply_theme()
    window.dashboard.add_member_button.click()
    assert window.esi_dialog is not None
    window.esi_dialog.close()
    P.apply_theme(P.DEFAULT_THEME)
    window.shutdown()


def test_selector_without_stats_shows_fleet_and_add_member(qapp):
    page = DashboardPage(hours=1, collect=fake_collect())
    page.show_data(raw_for(1, members=[]))
    texts = [btn.text() for btn in _selector_buttons(page)]
    assert texts == ["Fleet", "+ Adicionar personagem"]
    assert page.detail_buttons[None].isChecked()
    assert not page.add_member_button.isCheckable()
    page._last_raw = ({"hours": 1, "members": [], "wallets": {}}, None)   # raw sem stats
    page._render_details()
    assert [btn.text() for btn in _selector_buttons(page)] == [
        "Fleet", "+ Adicionar personagem"]
    page.close_page()
