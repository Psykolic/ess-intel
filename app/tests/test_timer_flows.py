"""F2: os cliques do primeiro minuto, rodando o motor de verdade na janela Qt."""

from __future__ import annotations

import ast
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest

from ess_intel.timer_window import TimerWindow
from evetimer.config.constants import TOTAL_SECONDS
from evetimer.core import confidence

HEADER = ("------------------------------------------------------------\n"
          "  Gamelog\n  Listener: Piloto Teste\n  Session Started: {ts}\n"
          "------------------------------------------------------------\n")


def wait_until(qapp, cond, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def eve_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def gamelog(tmp_path):
    path = tmp_path / "20261205_030000_12345.txt"
    path.write_text(HEADER.format(ts=eve_now().strftime("%Y.%m.%d %H:%M:%S")), encoding="utf-8")
    return path


def test_new_bounty_line_starts_the_cycle(qapp, quiet_bridge, gamelog, monkeypatch):
    sync = {"name": "Piloto Teste", "path": str(gamelog)}
    window = TimerWindow(sync, {"cycle_mode": "legacy"}, start=False)
    monkeypatch.setattr(window, "_refresh_log_path", lambda: None)
    window._watch_interval_ms = 20
    window._start_engine()
    assert not window.running
    line = (f"[ {eve_now():%Y.%m.%d %H:%M:%S} ] (bounty) <color=0xff00aa00>"
            "1.000.000 ISK added to your next bounty payout\n")
    with gamelog.open("a", encoding="utf-8") as f:
        f.write(line)
    assert wait_until(qapp, lambda: window.running)
    assert window._first_anchor is not None
    assert window.time_label.text() in ("20:00", "19:59")
    window.close()


def test_reload_restarts_an_active_cycle(qapp, quiet_bridge, gamelog, monkeypatch):
    sync = {"name": "Piloto Teste", "path": str(gamelog)}
    window = TimerWindow(sync, {"cycle_mode": "legacy"}, start=False)
    monkeypatch.setattr(window, "_refresh_log_path", lambda: None)
    window.show()
    window.reload_btn.click()
    assert window.running
    assert window._latest_anchor_source == "payout-received"
    assert window.status_label.full_text().startswith("payout recebido · EVE ")
    assert window.start_btn.accessibleName() == "Pausar"
    window.close()


def test_tick_to_zero_rolls_over_without_payout(qapp, quiet_bridge, monkeypatch):
    window = TimerWindow(None, {"cycle_mode": "legacy"}, start=False)
    beeps = []
    monkeypatch.setattr(window, "_beep", beeps.append)
    window.start()
    window.remaining = 1
    window._deadline = time.monotonic() + 0.15
    window._schedule()
    assert wait_until(qapp, lambda: 4 in beeps)
    assert window.running
    assert window.remaining > TOTAL_SECONDS - 5
    assert window.progress.fraction > 0.99
    window.close()


def test_wallet_sync_without_esi_says_so(qapp, quiet_bridge, monkeypatch):
    window = TimerWindow({"name": "Piloto Teste", "path": None}, {}, start=False)
    monkeypatch.setattr(window, "_wallet_enabled", lambda: False)
    window._sync_wallet_now()
    assert window.status_label.full_text() == "Wallet ESI não configurada para este personagem"
    window.close()


def confidence_labels():
    """Todo rótulo que ``core/confidence.py`` pode devolver (lido da AST)."""
    tree = ast.parse(Path(confidence.__file__).read_text(encoding="utf-8"))
    labels = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            first = node.value.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                labels.add(first.value)
    return labels


def test_every_confidence_label_fits_the_compact_header(qapp):
    labels = confidence_labels()
    assert {"ESTIMADO", "AGUARDA", "CONFIRMANDO", "REFERÊNCIA"} <= labels
    window = TimerWindow({"name": "Piloto", "path": None}, {"visual_mode": "compact"}, start=False)
    window.show()
    for label in sorted(labels):
        window._show_confidence(label, "fg_warn")
        qapp.processEvents()
        badge = window.confidence_label.geometry()
        assert window.time_label.geometry().right() < badge.left(), label
        assert badge.right() <= window.panel.contentsRect().right(), label
    window.close()


def test_main_returns_when_the_window_closes(qapp, monkeypatch):
    from PySide6.QtWidgets import QApplication

    import ess_intel.__main__ as entry

    monkeypatch.setattr(QApplication, "__new__", lambda cls, *a, **k: qapp)
    monkeypatch.setattr(QApplication, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr("evetimer.services.timer_engine.read_bridge", lambda: ("off", [], None))

    def close_soon():
        for widget in qapp.topLevelWidgets():
            if isinstance(widget, TimerWindow):
                widget.close()

    QTimer.singleShot(200, close_soon)
    started = time.monotonic()
    assert entry.main(["--sem-personagem"]) == 0
    assert time.monotonic() - started < 5
