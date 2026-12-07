"""F4b: o intel roda dentro do ESS-Intel e o alerta chega em memória.

Testes offscreen, com ``EVE_INTEL_HOME`` temporário, SDE sintético, chatlog
sintético e resolvedor de pasta injetado — nunca a pasta real do usuário.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QLockFile
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from tests.chatlog_factories import build_chatlog
from tests.factories import make_sde_dir

from ess_intel.dashboard_page import DashboardPage
from ess_intel.intel_service import LOCK_FILENAME, IntelService
from ess_intel.timer_window import TimerWindow
from eve_intel.bridge import write_bridge
from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.sde import import_sde
from eve_intel.sde.service import recompute_distances_for_prefs

OLD_SESSION = "2026.11.26 13:00:00"


def _iso_z() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def wait_until(qapp, cond, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return cond()


def _header(session: str) -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        "\tChannel ID:      'intel.neo'",
        "\tChannel Name:    'NEO Intel'",
        "\tListener:        Psykolic",
        f"\tSession started: {session}",
        "\t-------------------------------------------------------------",
    ]


def _eve_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y.%m.%d %H:%M:%S")


def _append(path: Path, text: str) -> None:
    line = f"[ {_eve_now()} ] Killer > {text}\n"
    with open(path, "ab") as handle:
        handle.write(line.encode("utf-16-le"))


def _prepare(tmp_path, monkeypatch):
    """Home do intel com SDE/prefs/banco prontos e uma pasta de chatlogs."""
    home = tmp_path / "eve-intel-home"
    home.mkdir()
    monkeypatch.setenv("EVE_INTEL_HOME", str(home))
    monkeypatch.delenv("EVE_INTEL_DB", raising=False)

    database = Database(home / "intel.db")
    conn = database.connect()
    database.init_schema(conn)
    import_sde(conn, make_sde_dir(tmp_path))
    prefs = Preferences(home_system="Home-One", channels=[], sound_file=None)
    recompute_distances_for_prefs(conn, prefs)
    database.close()
    prefs.save(home / "prefs.json")
    Vocabulary.from_dict({"systems": {"dois": "Dois"}, "aliases": {}}).save(
        home / "vocabulary.yaml")

    logs = tmp_path / "chatlogs"
    logs.mkdir()
    build_chatlog(logs / "NEO Intel_20261126130000.txt",
                  header=_header(OLD_SESSION), lines=[])
    return home, logs


class FakePlayer:
    def __init__(self) -> None:
        self.played: list[str | None] = []

    def play(self, path: str | None = None) -> None:
        self.played.append(path)


@pytest.fixture
def service(tmp_path, monkeypatch):
    home, logs = _prepare(tmp_path, monkeypatch)
    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: logs)
    yield instance, home, logs
    instance.shutdown()


def _wait_live(qapp, service):
    assert wait_until(qapp, lambda: "seguindo" in service.window._live_status)


def test_intel_runs_hidden_and_round_reaches_source_without_bridge_file(qapp, service):
    instance, home, logs = service
    _wait_live(qapp, instance)
    assert instance.running and instance.window is not None
    assert not instance.window.isVisible()
    assert instance.window._embedded and instance.window._write_bridge_file is False
    assert instance.window.minimumWidth() == 0    # embutida cabe na aba de 800 px

    player = FakePlayer()
    instance.window._player = player
    _append(logs / "NEO Intel_20261126130000.txt", "Dois +3 neuts")

    assert wait_until(qapp, lambda: player.played)
    assert player.played == [None]                    # um som por evento
    assert wait_until(qapp, lambda: instance.source()[1])
    state, alerts, home_name = instance.source()
    assert state == "ok"
    assert home_name == "Home-One"
    assert [alert["system"] for alert in alerts] == ["Dois"]
    assert not (home / "ess-bridge.json").exists()    # o app não grava a ponte
    assert instance.shutdown()                        # thread terminou de verdade
    assert instance.window is None
    lock = QLockFile(str(instance.lock_path))         # a trava foi solta
    assert lock.tryLock(0)
    lock.unlock()


def test_timer_line_gets_the_alert_and_keeps_one_sound(qapp, service, monkeypatch):
    from evetimer.config.storage import _load_config, update_config

    update_config(intel_bridge_beep=True)             # valor salvo: mudo só no app
    instance, _home, logs = service
    _wait_live(qapp, instance)
    player = FakePlayer()
    instance.window._player = player

    window = TimerWindow(None, {"cycle_mode": "legacy"},
                         intel_source=instance.source, start=False)
    window.show()
    beeps: list[int] = []
    monkeypatch.setattr(window, "_beep", beeps.append)
    window._start_engine()
    assert wait_until(qapp, lambda: window._intel_monitor.primed)
    before = (window.remaining, window.running, window._cycle_phase, window._anchor_utc)

    _append(logs / "NEO Intel_20261126130000.txt", "Dois +3 neuts")
    assert wait_until(qapp, lambda: window._intel_level == "alerta")
    assert wait_until(qapp, lambda: player.played)
    QTest.qWait(150)
    qapp.processEvents()

    assert "Dois" in window._intel_text
    assert beeps == []                                # o som é o do intel
    assert player.played == [None]                    # exatamente um som
    assert _load_config().get("intel_bridge_beep") is True
    assert (window.remaining, window.running, window._cycle_phase,
            window._anchor_utc) == before             # ciclo intocado
    window.close()


def _palette_snapshot(app):
    roles = (QPalette.ColorRole.Window, QPalette.ColorRole.Base,
             QPalette.ColorRole.Text, QPalette.ColorRole.Button,
             QPalette.ColorRole.Highlight)
    return [app.palette().color(role).name() for role in roles]


def test_service_and_embedded_config_never_touch_app_theme(qapp, tmp_path, monkeypatch):
    home, logs = _prepare(tmp_path, monkeypatch)
    style, palette = qapp.styleSheet(), _palette_snapshot(qapp)

    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: logs)
    try:
        assert instance.running
        assert qapp.styleSheet() == style
        assert _palette_snapshot(qapp) == palette

        from eve_intel.intel.vocabulary import Vocabulary
        from eve_intel.ui.config_model import draft_from

        draft = draft_from(instance.window.prefs, Vocabulary.defaults())
        draft.prefs.theme = "dark" if draft.prefs.theme != "dark" else "light"
        assert instance.window.apply_config(draft)
        assert qapp.styleSheet() == style
        assert _palette_snapshot(qapp) == palette
    finally:
        instance.shutdown()


def test_fresh_bridge_does_not_block_the_live_pipeline(qapp, tmp_path, monkeypatch):
    """#65: o app sempre sobe o pipeline; a ponte fresca fica só de fallback."""
    home, logs = _prepare(tmp_path, monkeypatch)
    bridge = home / "ess-bridge.json"
    monkeypatch.setattr("evetimer.services.intel_bridge.bridge_path", lambda: bridge)
    write_bridge(bridge, {
        "schema": 1,
        "written_at": _iso_z(),
        "home": "Home-One",
        "alerts": [{"event_id": 7, "system": "Dois", "jumps": 1,
                    "class": "sighting", "text": "Dois +3",
                    "occurred_at": _iso_z()}],
    })

    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: logs)
    try:
        assert instance.running and instance.window is not None
        assert instance.reason == ""
        assert wait_until(qapp, lambda: instance.source()[0] == "ok")
        state, alerts, home_name = instance.source()
        assert state == "ok" and home_name == "Home-One"
        assert alerts == []          # fonte em memória, não a ponte do avulso
        assert (home / LOCK_FILENAME).exists()   # o pipeline subiu
    finally:
        instance.shutdown()


def test_held_lock_skips_the_intel_and_keeps_file_source(qapp, tmp_path, monkeypatch):
    home, logs = _prepare(tmp_path, monkeypatch)
    bridge = home / "ess-bridge.json"
    monkeypatch.setattr("evetimer.services.intel_bridge.bridge_path", lambda: bridge)
    lock = QLockFile(str(home / LOCK_FILENAME))
    assert lock.tryLock(0)
    try:
        instance = IntelService(data_dir_resolver=lambda: home,
                                folder_resolver=lambda: logs)
        try:
            assert not instance.running and instance.window is None
            assert "ESS-Intel" in instance.reason
            assert instance.source() == ("off", [], None)
        finally:
            instance.shutdown()
    finally:
        lock.unlock()


def test_bootstrap_failure_still_opens_the_timer(qapp, tmp_path, monkeypatch):
    home, logs = _prepare(tmp_path, monkeypatch)
    bridge = home / "ess-bridge.json"
    monkeypatch.setattr("evetimer.services.intel_bridge.bridge_path", lambda: bridge)

    def broken(*_args, **_kwargs):
        raise RuntimeError("sem log")

    monkeypatch.setattr("eve_intel.utils.logging.setup_logging", broken)

    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: logs)
    try:
        assert not instance.running and instance.window is None
        assert "indisponível" in instance.reason
        assert instance.source() == ("off", [], None)

        window = TimerWindow(None, {"cycle_mode": "legacy"},
                             intel_source=instance.source, start=False)
        window.show()
        qapp.processEvents()
        assert window.isVisible()
        window.close()
    finally:
        instance.shutdown()


def test_main_opens_the_timer_when_intel_bootstrap_fails(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    import ess_intel.__main__ as entry

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("EVE_INTEL_HOME", str(home))
    monkeypatch.setattr("evetimer.services.intel_bridge.bridge_path",
                        lambda: home / "ess-bridge.json")

    def broken(*_args, **_kwargs):
        raise RuntimeError("sem log")

    monkeypatch.setattr("eve_intel.utils.logging.setup_logging", broken)
    monkeypatch.setattr(QApplication, "__new__", lambda cls, *a, **k: qapp)
    monkeypatch.setattr(QApplication, "__init__", lambda self, *a, **k: None)

    seen: list[bool] = []

    def close_soon():
        for widget in qapp.topLevelWidgets():
            if isinstance(widget, TimerWindow) and widget.isVisible():
                seen.append(True)
                widget.close()

    QTimer.singleShot(200, close_soon)
    assert entry.main(["--sem-personagem"]) == 0
    assert seen == [True]


def test_dashboard_chips_use_the_injected_source(qapp, monkeypatch):
    alert = {"event_id": 3, "system": "Dois", "jumps": 1,
             "class": "sighting", "text": "Dois +3",
             "occurred_at": "2026-12-05T04:00:00Z"}
    monkeypatch.setattr("ess_intel.dashboard_page.read_bridge",
                        lambda: (_ for _ in ()).throw(AssertionError("leu o disco")))

    def collect(hours, name, log, index=None, progress=None):
        return {"hours": hours, "since": None, "now": datetime.now(),
                "members": [], "stats": [], "wallets": {}, "history": False,
                "index": None, "index_info": None}

    page = DashboardPage(hours=1, collect=collect,
                         intel_source=lambda: ("ok", [alert], "Home-One"))
    chips = []
    page.chips_changed.connect(chips.append)
    page.refresh()
    assert wait_until(qapp, lambda: bool(chips))
    assert chips[-1]["intel"] == ("alerta", "Intel: alerta")
    page.close_page()
