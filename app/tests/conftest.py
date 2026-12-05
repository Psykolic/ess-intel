"""Ambiente isolado: Qt offscreen e HOME temporário (config/estado do ESS)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_HOME = tempfile.mkdtemp(prefix="ess-intel-app-")
for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
    os.environ[var] = _HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parents[2]
for sub in ("ess", "intel", "app"):
    sys.path.insert(0, str(REPO / sub))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ess_intel import palette

    app = QApplication.instance() or QApplication(["ess-intel-tests"])
    palette.load_fonts()
    yield app


@pytest.fixture
def quiet_bridge(monkeypatch):
    """A linha de intel lê o arquivo-ponte numa thread: aqui ela vem vazia."""
    monkeypatch.setattr("evetimer.services.timer_engine.read_bridge",
                        lambda: ("off", [], None))


@pytest.fixture(autouse=True)
def default_theme():
    """A paleta é estado de módulo: cada teste começa no tema padrão."""
    from ess_intel import palette

    palette.apply_theme(palette.DEFAULT_THEME)
    yield
    palette.apply_theme(palette.DEFAULT_THEME)
