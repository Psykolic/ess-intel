"""F2: cronômetro em Qt — agenda, paridade com o motor, três modos e intel."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QShortcut
from PySide6.QtTest import QTest

from ess_intel.timer_window import RELOAD_TIP, ULTRA_HEIGHT, WIDTH, TimerWindow
from evetimer.config.constants import TOTAL_SECONDS
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.cycle_host import FakeHost
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.services.timer_engine import TimerEngineMixin

LONG_INTEL = "Intel: hostil a 2 jumps — MGAM-4 +3 neuts, gang grande vindo de UL-4ZW (há 1 min)"


def make(qapp, mode="full", sync=None, start=False, **cfg):
    window = TimerWindow(sync, {"visual_mode": mode, **cfg}, start=start)
    window.show()
    qapp.processEvents()
    return window


def wait_until(qapp, cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def set_intel(window, level, text):
    window._intel_level, window._intel_text = level, text
    window._paint_intel()
    window._apply_intel_layout()


# --- agenda ------------------------------------------------------------------
def test_after_fires_once_and_cancel_prevents(qapp):
    window = make(qapp)
    fired = []
    window.after(5, lambda: fired.append("a"))
    job = window.after(5, lambda: fired.append("b"))
    window.after_cancel(job)
    assert wait_until(qapp, lambda: fired == ["a"])
    QTest.qWait(30)
    assert fired == ["a"]
    assert window._pending_after() == 0
    window.close()


def test_nothing_fires_after_close(qapp, quiet_bridge):
    window = make(qapp, start=True)
    fired = []
    window.after(20, lambda: fired.append(1))
    window.start()
    assert window._pending_after() > 0
    window.close()
    assert window._pending_after() == 0
    assert window.after(1, lambda: fired.append(2)) is None
    QTest.qWait(80)
    assert fired == []
    assert not window._host_alive()
    for name in ("_job", "_flash_job", "_state_job", "_intel_job", "_diag_job"):
        assert getattr(window, name) is None, name


# --- paridade com o motor (mesmo cenário no FakeHost e no Qt) ---------------
class FakeEngine(FakeHost, TimerEngineMixin, TimerSyncMixin, TimerCycleMixin):
    def __init__(self, sync, cfg):
        FakeHost.__init__(self)
        self._init_engine_state(sync, cfg)


def _scenario(engine):
    engine._restore_cycle = lambda: False
    engine._start_log_watch = lambda: None
    engine._persist_cycle_state = lambda: None
    engine._start_engine()
    engine.start()
    engine.pause()


def test_same_status_roles_as_fake_host(qapp, quiet_bridge):
    sync = {"name": "Piloto", "path": None}
    cfg = {"cycle_mode": "legacy", "visual_mode": "full"}
    fake = FakeEngine(sync, cfg)
    _scenario(fake)

    window = TimerWindow(sync, cfg, start=False)
    seen = []
    original = window._status

    def record(text, role=None):
        seen.append((text, role))
        original(text, role)

    window._status = record
    _scenario(window)
    assert seen == fake.statuses
    assert seen[0] == ("aguardando primeiro bounty novo · Reload reinicia", "fg_hint")
    assert window.status_label.full_text() == seen[-1][0]
    window.close()


# --- três modos --------------------------------------------------------------
@pytest.mark.parametrize("mode,max_h", [("full", 200), ("compact", 132), ("ultra", ULTRA_HEIGHT)])
def test_mode_sizes_match_design(qapp, mode, max_h):
    window = make(qapp, mode, sync={"name": "Piloto", "path": None})
    assert window.width() == WIDTH[mode]
    set_intel(window, "alerta", LONG_INTEL)
    qapp.processEvents()
    assert window.width() == WIDTH[mode]
    assert window.height() <= max_h
    if mode == "ultra":
        assert window.height() == ULTRA_HEIGHT
        assert window.panel.intel_edge
        assert "MGAM-4" in window.panel.toolTip()
    window.close()


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_intel_line_grows_window_and_fits_inside(qapp, mode):
    window = make(qapp, mode)
    base = window.height()
    assert not window.intel_label.isVisible()
    set_intel(window, "alerta", LONG_INTEL)
    qapp.processEvents()
    assert window.intel_label.isVisible()
    assert window.height() > base
    label = window.intel_label.geometry()
    inner = window.panel.contentsRect()
    assert inner.contains(label), (label, inner)
    # texto longo: corta com reticências, texto inteiro no tooltip
    assert window.intel_label.toolTip() == LONG_INTEL
    set_intel(window, "nada", "")
    qapp.processEvents()
    assert not window.intel_label.isVisible()
    assert window.height() == base
    window.close()


def test_switching_mode_rebuilds_and_persists(qapp, monkeypatch):
    saved = {}
    monkeypatch.setattr("ess_intel.timer_window.update_config", lambda **kw: saved.update(kw))
    window = make(qapp, "full")
    window._status("relógio calibrado", "fg_sync")
    window._set_visual("compact")
    qapp.processEvents()
    assert saved == {"visual_mode": "compact"}
    assert window.width() == WIDTH["compact"]
    assert window.status_label is None
    assert "relógio calibrado" in window.panel.toolTip()
    window._set_visual("full")
    assert window.status_label.full_text() == "relógio calibrado"
    window.close()


def test_menu_offers_modes_and_actions(qapp):
    window = make(qapp, "full", sync={"name": "Piloto", "path": None})
    menu = window._show_menu(None)
    labels = [a.text() for a in menu.actions() if a.text()]
    assert labels[:3] == ["Visual: Normal", "Visual: Compacto", "Visual: Ultra"]
    assert [a.isChecked() for a in menu.actions()[:3]] == [True, False, False]
    assert "Sincronizar agora (Wallet)" in labels and "Fechar (Esc)" in labels
    window.close()


def test_shortcuts(qapp):
    window = make(qapp)
    keys = {s.key().toString() for s in window.findChildren(QShortcut)}
    assert keys == {"F4", "F8", "F9", "Esc"}
    asked = []
    window.dashboard_requested.connect(lambda: asked.append(1))
    window._open_dashboard()
    assert asked == [1]
    window.close()


# --- desenho -----------------------------------------------------------------
def test_render_shows_tenths_in_last_ten_seconds(qapp):
    window = make(qapp)
    assert window.time_label.text() == "20:00"
    window.running = True
    window.remaining = 8
    window._deadline = time.monotonic() + 7.45
    window._render()
    assert window.time_label.text() == "00:07.5"
    assert window.progress.fraction == pytest.approx(8 / TOTAL_SECONDS)
    window.running = False
    window._deadline = None
    window.close()


@pytest.mark.parametrize("mode,shown",
                         [("full", "ESTIMADO"), ("compact", "ESTIMADO"), ("ultra", "")])
def test_confidence_badge_per_mode(qapp, mode, shown):
    window = make(qapp, mode, sync={"name": "Piloto", "path": None})
    window._show_confidence("ESTIMADO", "fg_warn")
    assert window.confidence_label.text() == shown
    assert window.confidence_label.toolTip() == "ESTIMADO"
    window.close()


def test_running_style_toggles_start_button(qapp):
    window = make(qapp)
    window._set_running_style(True)
    assert window.start_btn.accessibleName() == "Pausar"
    window._set_running_style(False)
    assert window.start_btn.accessibleName() == "Iniciar"
    window.close()


def test_reload_button_only_with_character(qapp):
    manual = make(qapp)
    assert manual.reload_btn is None
    manual.close()
    synced = make(qapp, sync={"name": "Piloto", "path": None})
    assert synced.reload_btn is not None
    assert synced.reload_btn.accessibleName() == "Reload: payout recebido"
    synced.close()


@pytest.mark.parametrize("theme", ["claro", "escuro"])
def test_ultra_has_compact_buttons_and_time_fits(qapp, theme, monkeypatch):
    # Relógio fixo: no Windows o monotônico pode não avançar entre as duas
    # leituras e (t+9.9)-t vira 9.900000000000002 ("00:10.0"). Com 9.85 o
    # arredondamento para cima ainda mostra "00:09.9" mesmo com o erro.
    now = 1000.0
    monkeypatch.setattr("ess_intel.timer_window.time.monotonic", lambda: now)
    window = make(qapp, "ultra", sync={"name": "Piloto", "path": None}, theme=theme)
    assert (window.width(), window.height()) == (WIDTH["ultra"], ULTRA_HEIGHT)
    assert window.start_btn is not None
    assert window.start_btn.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert window.reload_btn is not None
    assert window.reload_btn.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert window.reload_btn.accessibleName() == "Reload: payout recebido"
    assert window.reload_btn.toolTip() == RELOAD_TIP
    assert window.dashboard_btn is None

    # "00:09.9" é o texto mais largo: cabe sem encostar no ponto nem nos botões.
    window.running = True
    window.remaining = 9
    window._deadline = now + 9.85
    window._render()
    qapp.processEvents()
    shown = window.time_label.text()
    assert shown == "00:09.9"
    assert window.time_label.width() >= window.time_label.fontMetrics().horizontalAdvance(shown)
    assert window.time_label.geometry().right() < window.confidence_label.geometry().left()
    assert window.confidence_label.geometry().right() < window.start_btn.geometry().left()
    assert window.start_btn.geometry().right() < window.reload_btn.geometry().left()
    assert window.reload_btn.geometry().right() <= window.panel.contentsRect().right()
    window.close()


def test_ultra_buttons_keep_state_and_reload_needs_character(qapp, monkeypatch):
    monkeypatch.setattr("ess_intel.timer_window.update_config", lambda **kw: None)
    manual = make(qapp, "ultra")
    assert manual.start_btn is not None
    assert manual.reload_btn is None
    manual.close()

    window = make(qapp, "ultra", sync={"name": "Piloto", "path": None})
    window.start_btn.click()
    qapp.processEvents()
    assert window.running
    for change in (lambda: window._set_visual("full"),
                   lambda: window._set_visual("ultra"),
                   lambda: window._set_theme("escuro")):
        change()
        qapp.processEvents()
        assert window.start_btn.accessibleName() == "Pausar"
        assert window.start_btn.text() == "❚❚"
    assert window.width() == WIDTH["ultra"]
    window.start_btn.click()
    qapp.processEvents()
    assert not window.running
    assert window.start_btn.accessibleName() == "Iniciar"
    window.close()


def test_wallet_phase_suffix_on_status(qapp):
    window = make(qapp)
    window._wallet_phase_divergence_s = 42.0
    window._status("ciclo", "fg_sync")
    assert window.status_label.full_text() == "ciclo · ⚠ fase deslocada +42s"
    window.close()
