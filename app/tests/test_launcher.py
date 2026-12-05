"""Lançador da prévia: sempre ``.pyw``, ``.venv`` sob demanda e erro visível."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LAUNCHER = REPO / "app" / "launcher" / "ESS-Intel.pyw"


def load_launcher():
    """Carrega o ``.pyw`` como módulo sem executar ``main`` (``__name__`` não é ``__main__``)."""
    loader = importlib.machinery.SourceFileLoader("ess_intel_launcher", str(LAUNCHER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    module = load_launcher()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "VENV", tmp_path / ".venv")
    return module


def _make_ready_venv(launcher) -> None:
    """``.venv`` falso no formato do sistema atual (Windows: Scripts/ e Lib/)."""
    python = launcher.venv_python()
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    site = "Lib/site-packages" if launcher.WINDOWS else "lib/python3.12/site-packages"
    (launcher.VENV / site / "pip").mkdir(parents=True)


def test_needs_install_without_venv(launcher, tmp_path):
    assert launcher.needs_install() is True
    assert not (tmp_path / ".venv").exists()


def test_install_steps_create_venv_and_install_pyside6(launcher):
    commands = [" ".join(command) for _title, command in launcher.install_steps()]
    assert any("-m venv" in command for command in commands)
    assert any("PySide6>=6.7" in command for command in commands)


def test_marker_hash_controls_needs_install(launcher, tmp_path):
    venv = tmp_path / ".venv"
    _make_ready_venv(launcher)
    marker = venv / "ess-intel-instalado.txt"
    marker.write_text(launcher.requirement_hash(), encoding="utf-8")
    assert launcher.needs_install() is False
    marker.write_text("hash antigo", encoding="utf-8")
    assert launcher.needs_install() is True


def test_verificar_returns_zero_without_creating_venv(launcher, tmp_path, capsys):
    assert launcher.main(["--verificar"]) == 0
    assert not (tmp_path / ".venv").exists()
    assert "precisa instalar: True" in capsys.readouterr().out


def test_old_python_shows_error_and_does_nothing(launcher, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(launcher, "_show_error", lambda title, msg: shown.append(title))
    monkeypatch.setattr(launcher.sys, "version_info", (3, 9, 0))
    assert launcher.main([]) == 1
    assert shown == ["ESS-Intel — Python antigo"]
    assert not (tmp_path / ".venv").exists()


def test_open_failure_writes_log_and_shows_error(launcher, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(launcher, "_show_error",
                        lambda title, message: shown.append((title, message)))

    def boom(*_args, **_kwargs):
        raise RuntimeError("falha simulada do ess_intel")

    monkeypatch.setattr(launcher.runpy, "run_module", boom)
    assert launcher.run_app() == 1
    log = (tmp_path / "erro_ao_abrir.log").read_text(encoding="utf-8")
    assert "RuntimeError: falha simulada do ess_intel" in log
    assert shown and "erro_ao_abrir.log" in shown[0][1]
