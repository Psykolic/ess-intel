"""Tela de escolha de personagem (ESS-Intel): lista, estados e fluxo do app."""

from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest
import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ess_intel import palette as P
from ess_intel.character_picker import CharacterPicker
from ess_intel.timer_window import TimerWindow
from evetimer.core.timekeeping import _utc_now


def wait_until(qapp, cond, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def listeners():
    now = _utc_now()
    return [
        {"name": "Piloto Alfa", "path": "alfa.txt",
         "anchor": now - timedelta(minutes=5), "mtime": 2.0},
        {"name": "Piloto Beta", "path": "beta.txt", "anchor": None, "mtime": 1.0},
    ]


def test_rows_show_the_session_state_and_start_needs_a_selection(qapp, monkeypatch):
    items = listeners()
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    picker = CharacterPicker()
    try:
        picker.show()
        assert wait_until(qapp, lambda: len(picker.rows) == 2)
        assert picker.status_label.text() == "2 personagem(ns) — clique para selecionar."
        first, second = picker._row_widgets
        assert first.name_label.text() == "Piloto Alfa"
        assert first.status_label.text().startswith("Sessão ativa (há ")
        assert second.name_label.text() == "Piloto Beta"
        assert second.status_label.text() == "Sem sessão ativa no log"
        assert not picker.start_btn.isEnabled()

        picker.select(1)
        assert picker.start_btn.isEnabled()
        assert picker.status_label.text() == "Selecionado: Piloto Beta"

        chosen = []
        picker.chosen.connect(chosen.append)
        picker.start_btn.click()
        assert chosen == [items[1]]
        assert not picker.isVisible()
    finally:
        picker.close()


def test_double_click_a_row_starts_with_that_character(qapp, monkeypatch):
    items = listeners()
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    picker = CharacterPicker()
    try:
        picker.show()
        assert wait_until(qapp, lambda: len(picker.rows) == 2)
        chosen = []
        picker.chosen.connect(chosen.append)
        QTest.mouseDClick(picker._row_widgets[0], Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert chosen == [items[0]]
        assert not picker.isVisible()
    finally:
        picker.close()


def test_without_gamelog_shows_the_message_and_manual_stays_available(qapp, monkeypatch):
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: [])
    picker = CharacterPicker()
    try:
        picker.show()
        assert wait_until(
            qapp, lambda: picker.status_label.text() == "Nenhum Gamelog encontrado.")
        assert picker.rows == []
        assert not picker.start_btn.isEnabled()
        assert picker.manual_btn.isEnabled()

        manual = []
        picker.manual_requested.connect(lambda: manual.append(True))
        picker.manual_btn.click()
        assert manual == [True]
        assert not picker.isVisible()
    finally:
        picker.close()


def test_the_gamelog_is_read_in_a_thread_without_freezing_the_screen(qapp, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_scan():
        started.set()
        release.wait(2)
        return []

    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", slow_scan)
    picker = CharacterPicker()
    try:
        picker.show()
        assert wait_until(qapp, started.is_set, timeout=2)
        qapp.processEvents()
        assert picker.status_label.text() == "lendo Gamelogs…"
        assert picker.rows == []
        release.set()
        assert wait_until(
            qapp, lambda: picker.status_label.text() == "Nenhum Gamelog encontrado.")
    finally:
        release.set()
        picker.close()


def test_refresh_reads_the_gamelogs_again(qapp, monkeypatch):
    items = listeners()
    calls = []

    def scan():
        calls.append(True)
        return items if len(calls) > 1 else []

    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", scan)
    picker = CharacterPicker()
    try:
        picker.show()
        assert wait_until(
            qapp, lambda: picker.status_label.text() == "Nenhum Gamelog encontrado.")
        picker.select(0)   # sem linhas: não liga o Iniciar
        assert not picker.start_btn.isEnabled()
        picker.refresh_btn.click()
        assert wait_until(qapp, lambda: len(picker.rows) == 2)
        assert len(calls) == 2
        assert not picker.start_btn.isEnabled()   # a nova leitura limpa a seleção
    finally:
        picker.close()


def test_close_and_escape_cancel_the_app_once(qapp, monkeypatch):
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: [])
    picker = CharacterPicker()
    cancelled = []
    picker.cancelled.connect(lambda: cancelled.append(True))
    try:
        picker.show()
        picker.close()
        assert cancelled == [True]
    finally:
        picker.close()

    other = CharacterPicker()
    cancelled = []
    other.cancelled.connect(lambda: cancelled.append(True))
    try:
        other.show()
        other.activateWindow()
        qapp.processEvents()
        QTest.keyClick(other, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert cancelled == [True]
    finally:
        if shiboken6.isValid(other):
            other.close()


@pytest.mark.parametrize("theme", ("claro", "escuro"))
def test_picker_follows_the_active_palette(qapp, monkeypatch, theme):
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: [])
    P.apply_theme(theme)
    picker = CharacterPicker()
    try:
        css = picker.styleSheet().lower()
        assert P.BG.lower() in css
        assert P.PANEL.lower() in css
        assert P.CYCLE.lower() in css
    finally:
        picker.close()


# --------------------------------------------------------------------------- #
# Fluxo do shell: escolha antes do cronômetro, --char/--sem-personagem pulam.  #
# --------------------------------------------------------------------------- #

class _FakeIntel:
    def __init__(self):
        self.source = lambda: ("off", [], None)
        self.owns_sound = False
        self.shutdowns = 0

    def shutdown(self, timeout_ms=5000):
        self.shutdowns += 1
        return True


def _patch_entry(monkeypatch, qapp, intel):
    monkeypatch.setattr("ess_intel.intel_service.IntelService", lambda: intel)
    monkeypatch.setattr(QApplication, "__new__", lambda cls, *a, **k: qapp)
    monkeypatch.setattr(QApplication, "__init__", lambda self, *a, **k: None)


def _top(widget_type):
    return [widget for widget in QApplication.instance().topLevelWidgets()
            if isinstance(widget, widget_type)]


def _visible(widget_type):
    """Janelas daquele tipo ainda na tela (restos ocultos de outro teste não contam)."""
    return [widget for widget in _top(widget_type) if widget.isVisible()]


def test_main_opens_the_picker_before_the_timer_and_uses_the_chosen_log(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    items = listeners()
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    created = []
    monkeypatch.setattr("ess_intel.intel_service.IntelService",
                        lambda: created.append(True) or intel)
    failures = []
    seen = {}

    def cleanup():
        for picker in _top(CharacterPicker):
            picker.close()
            picker.deleteLater()
        for timer in _top(TimerWindow):
            timer.close()
            timer.deleteLater()
        qapp.processEvents()

    def finish():
        timers = _visible(TimerWindow)
        if len(timers) != 1:
            failures.append(f"cronômetros abertos: {len(timers)}")
        else:
            seen["timer"] = timers[0]
            if timers[0].sync_info != items[0]:
                failures.append(f"personagem do cronômetro: {timers[0].sync_info}")
        cleanup()

    def act(attempt=0):
        if _visible(TimerWindow):
            failures.append("o cronômetro abriu antes da escolha")
            cleanup()
            return
        pickers = _visible(CharacterPicker)
        if pickers and created != [True]:
            # O intel nasce na abertura do app, sem esperar a escolha.
            failures.append("o intel não subiu antes da tela de escolha")
        if not pickers or not pickers[0].rows:
            if attempt >= 100:
                failures.append("a tela de escolha ou os Gamelogs não abriram")
                cleanup()
                return
            QTimer.singleShot(50, lambda: act(attempt + 1))
            return
        pickers[0].select(0)
        pickers[0].start_selected()
        QTimer.singleShot(200, finish)

    QTimer.singleShot(0, act)
    assert entry.main([]) == 0
    assert failures == []
    assert seen["timer"].sync_info == items[0]
    assert intel.shutdowns >= 1


def test_main_closing_the_picker_shuts_the_intel_down(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: [])
    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    failures = []

    def close_it(attempt=0):
        pickers = _visible(CharacterPicker)
        if not pickers:
            if attempt >= 100:
                failures.append("a tela de escolha não abriu")
                return
            QTimer.singleShot(50, lambda: close_it(attempt + 1))
            return
        pickers[0].close()

    QTimer.singleShot(0, close_it)
    assert entry.main([]) == 0
    assert failures == []
    assert intel.shutdowns >= 1
    assert _visible(TimerWindow) == []


def test_main_char_skips_the_picker(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    items = listeners()
    monkeypatch.setattr(entry, "pick_character", lambda name: items[0])
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    failures = []
    seen = {}

    def close_timer(attempt=0):
        if _visible(CharacterPicker):
            failures.append("a tela de escolha abriu com --char")
            for picker in _visible(CharacterPicker):
                picker.close()
            return
        timers = _visible(TimerWindow)
        if not timers:
            if attempt >= 100:
                failures.append("o cronômetro não abriu")
                return
            QTimer.singleShot(50, lambda: close_timer(attempt + 1))
            return
        seen["timer"] = timers[0]
        timers[0].close()

    QTimer.singleShot(0, close_timer)
    assert entry.main(["--char", "Piloto Alfa"]) == 0
    assert failures == []
    assert seen["timer"].sync_info == items[0]


def test_main_bad_char_exits_before_the_intel_starts(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    created = []
    _patch_entry(monkeypatch, qapp, _FakeIntel())
    monkeypatch.setattr("ess_intel.intel_service.IntelService",
                        lambda: created.append(True) or _FakeIntel())

    def missing(name):
        raise SystemExit(f"personagem não encontrado nos Gamelogs: {name}")

    monkeypatch.setattr(entry, "pick_character", missing)
    with pytest.raises(SystemExit):
        entry.main(["--char", "Ninguém"])
    assert created == []


def test_main_sem_personagem_skips_the_picker(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    monkeypatch.setattr(entry, "pick_character",
                        lambda name: pytest.fail("não devia ler Gamelog"))
    failures = []
    seen = {}

    def close_timer(attempt=0):
        if _visible(CharacterPicker):
            failures.append("a tela de escolha abriu com --sem-personagem")
            for picker in _visible(CharacterPicker):
                picker.close()
            return
        timers = _visible(TimerWindow)
        if not timers:
            if attempt >= 100:
                failures.append("o cronômetro não abriu")
                return
            QTimer.singleShot(50, lambda: close_timer(attempt + 1))
            return
        seen["timer"] = timers[0]
        timers[0].close()

    QTimer.singleShot(0, close_timer)
    assert entry.main(["--sem-personagem"]) == 0
    assert failures == []
    assert seen["timer"].sync_info is None


def test_main_manual_continuation_starts_a_timer_without_character(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    items = listeners()
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    failures = []
    seen = {}

    def cleanup():
        for picker in _top(CharacterPicker):
            picker.close()
            picker.deleteLater()
        for timer in _top(TimerWindow):
            timer.close()
            timer.deleteLater()
        qapp.processEvents()

    def finish():
        timers = _visible(TimerWindow)
        if len(timers) != 1:
            failures.append(f"cronômetros abertos: {len(timers)}")
        else:
            seen["timer"] = timers[0]
            if timers[0].sync_info is not None:
                failures.append(f"personagem do cronômetro: {timers[0].sync_info}")
        cleanup()

    def act(attempt=0):
        pickers = _visible(CharacterPicker)
        if not pickers or not pickers[0].rows:
            if attempt >= 100:
                failures.append("a tela de escolha ou os Gamelogs não abriram")
                cleanup()
                return
            QTimer.singleShot(50, lambda: act(attempt + 1))
            return
        pickers[0].manual_btn.click()
        QTimer.singleShot(200, finish)

    QTimer.singleShot(0, act)
    assert entry.main([]) == 0
    assert failures == []
    assert seen["timer"].sync_info is None
    assert intel.shutdowns >= 1


def test_main_dashboard_uses_the_chosen_character(qapp, monkeypatch):
    from ess_intel import __main__ as entry

    items = listeners()
    monkeypatch.setattr("ess_intel.character_picker.scan_listeners", lambda: items)
    intel = _FakeIntel()
    _patch_entry(monkeypatch, qapp, intel)
    opened = []

    class _FakeWindow:
        def __init__(self, name=None, log=None, **kwargs):
            opened.append((name, log))

        def open(self):
            pass

        def apply_theme(self):
            pass

        def shutdown(self):
            pass

    monkeypatch.setattr("ess_intel.main_window.MainWindow", _FakeWindow)
    failures = []

    def cleanup():
        for picker in _top(CharacterPicker):
            picker.close()
            picker.deleteLater()
        for timer in _top(TimerWindow):
            timer.close()
            timer.deleteLater()
        qapp.processEvents()

    def finish():
        expected = [(items[0]["name"], items[0]["path"])]
        if opened != expected:
            failures.append(f"dashboard recebeu: {opened}")
        cleanup()

    def open_dashboard():
        timers = _visible(TimerWindow)
        if not timers:
            failures.append("o cronômetro não abriu")
            cleanup()
            return
        timers[0].dashboard_requested.emit()
        QTimer.singleShot(100, finish)

    def act(attempt=0):
        pickers = _visible(CharacterPicker)
        if not pickers or not pickers[0].rows:
            if attempt >= 100:
                failures.append("a tela de escolha ou os Gamelogs não abriram")
                cleanup()
                return
            QTimer.singleShot(50, lambda: act(attempt + 1))
            return
        pickers[0].select(0)
        pickers[0].start_selected()
        QTimer.singleShot(100, open_dashboard)

    QTimer.singleShot(0, act)
    assert entry.main([]) == 0
    assert failures == []
    assert opened == [(items[0]["name"], items[0]["path"])]
