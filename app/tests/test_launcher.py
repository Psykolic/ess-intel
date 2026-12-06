"""Lançador da prévia: sempre ``.pyw``, ``.venv`` sob demanda e erro visível."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LAUNCHER = REPO / "app" / "launcher" / "ESS-Intel.pyw"
_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9_.-]+)")


def _requirements_by_name(requirements):
    """``{"pyside6": "PySide6>=6.7", ...}`` (nome normalizado, requisito original)."""
    result = {}
    for requirement in requirements:
        match = _REQUIREMENT_NAME.match(requirement)
        assert match, requirement
        name = match.group(1).lower().replace("_", "-").replace(".", "-")
        result[name] = requirement
    return result


def _esi_requirements():
    """Linhas de ``ess/requirements-esi.txt`` (o login ESI importa jwt e keyring)."""
    text = (REPO / "ess" / "requirements-esi.txt").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]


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
    install = next(command for command in commands
                   if "pip install" in command and "--upgrade" not in command)
    for requirement in launcher.REQUIREMENTS:
        assert requirement in install


def test_launcher_requirements_follow_intel_pyproject(launcher):
    """A lista do lançador não pode divergir das dependências do intel."""
    try:
        import tomllib
    except ModuleNotFoundError:   # Python 3.10 sem o backport: nada a comparar
        pytest.skip("tomllib (Python 3.11+) necessário para ler o pyproject")
    with open(REPO / "intel" / "pyproject.toml", "rb") as handle:
        intel = tomllib.load(handle)["project"]["dependencies"]
    intel_by_name = _requirements_by_name(intel)
    # As entradas de ess/requirements-esi.txt são extras legítimas do lançador;
    # todo o resto continua tendo de bater com o pyproject do intel.
    esi = _esi_requirements()
    launcher_requirements = [r for r in launcher.REQUIREMENTS if r not in esi]
    launcher_by_name = _requirements_by_name(launcher_requirements)

    assert set(launcher_by_name) == set(intel_by_name)
    for name, requirement in launcher_by_name.items():
        if name == "pyside6":
            assert requirement == "PySide6>=6.7"
        else:
            assert requirement == intel_by_name[name]


def test_launcher_requirements_include_esi_login(launcher, monkeypatch):
    """Sem jwt/keyring o login ESI pede ``pip install -r requirements-esi.txt``."""
    esi = _esi_requirements()
    assert esi, "ess/requirements-esi.txt vazio?"
    for requirement in esi:
        assert requirement in launcher.REQUIREMENTS
    # O marcador hasheia a lista inteira: um .venv montado antes das linhas do
    # ESI entra sozinho em "precisa instalar" e é refeito.
    installed_before_esi = launcher.requirement_hash()
    monkeypatch.setattr(launcher, "REQUIREMENTS",
                        [r for r in launcher.REQUIREMENTS if r not in esi])
    assert launcher.requirement_hash() != installed_before_esi


def test_marker_hash_covers_the_whole_requirement_list(launcher, monkeypatch):
    before = launcher.requirement_hash()
    monkeypatch.setattr(launcher, "REQUIREMENTS",
                        [*launcher.REQUIREMENTS, "pacote-extra>=1"])
    assert launcher.requirement_hash() != before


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


# ---------------------------------------------------------------------- #
# Pasta/pacote: recusar zip do Explorer, pacote incompleto e caminho longo #
# ---------------------------------------------------------------------- #


def _make_package(root: Path) -> None:
    (root / "app" / "ess_intel").mkdir(parents=True)


def _use_root(launcher, monkeypatch, root: Path) -> None:
    monkeypatch.setattr(launcher, "ROOT", root)
    monkeypatch.setattr(launcher, "VENV", root / ".venv")


def _ready_install(launcher) -> None:
    _make_ready_venv(launcher)
    launcher.marker_path().write_text(launcher.requirement_hash(), encoding="utf-8")


def _long_root(tmp_path: Path) -> Path:
    root = tmp_path / ("ess-intel-" + "a" * 120)
    assert len(str(root)) > 100
    return root


def _no_install(monkeypatch, launcher) -> None:
    monkeypatch.setattr(launcher, "install_with_window",
                        lambda: pytest.fail("não podia instalar"))


@pytest.mark.parametrize("component", ["x.zip.8bf", "Temp1_x.zip", "TEMP1_X.ZIP"])
def test_refuses_folder_inside_explorer_zip_temp(launcher, tmp_path, monkeypatch, component):
    temp = tmp_path / "Temp"
    root = temp / component / "ESS-Intel-preview"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(temp))
    shown = []
    monkeypatch.setattr(launcher, "_show_error",
                        lambda title, message: shown.append((title, message)))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 1
    assert not (root / ".venv").exists()
    assert len(shown) == 1
    assert "Extrair tudo" in shown[0][1]
    assert "C:\\ESS-Intel" in shown[0][1]


def test_refuses_incomplete_package(launcher, tmp_path, monkeypatch):
    root = tmp_path / "ESS-Intel"
    root.mkdir()
    _use_root(launcher, monkeypatch, root)
    shown = []
    monkeypatch.setattr(launcher, "_show_error",
                        lambda title, message: shown.append((title, message)))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 1
    assert not (root / ".venv").exists()
    assert len(shown) == 1
    assert "Extrair tudo" in shown[0][1]
    assert "app/ess_intel" in shown[0][1]


def test_windows_long_path_refuses_install(launcher, tmp_path, monkeypatch):
    root = _long_root(tmp_path)
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher, "WINDOWS", True)
    shown = []
    monkeypatch.setattr(launcher, "_show_error",
                        lambda title, message: shown.append((title, message)))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 1
    assert not (root / ".venv").exists()
    assert len(shown) == 1
    assert "longo demais" in shown[0][1]
    assert "pasta curta" in shown[0][1]


def test_windows_long_path_with_ready_install_still_opens(launcher, tmp_path, monkeypatch):
    root = _long_root(tmp_path)
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher, "WINDOWS", True)
    _ready_install(launcher)
    launched = []
    monkeypatch.setattr(launcher, "launch_from_venv", lambda: launched.append(True))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 0
    assert launched == [True]


def test_plain_temp_folder_without_zip_still_opens(launcher, tmp_path, monkeypatch):
    temp = tmp_path / "Temp"
    root = temp / "pytest-1" / "ESS-Intel"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(temp))
    _ready_install(launcher)
    launched = []
    monkeypatch.setattr(launcher, "launch_from_venv", lambda: launched.append(True))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 0
    assert launched == [True]


def test_normal_folder_still_opens(launcher, tmp_path, monkeypatch):
    root = tmp_path / "ESS-Intel"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    _ready_install(launcher)
    launched = []
    monkeypatch.setattr(launcher, "launch_from_venv", lambda: launched.append(True))
    _no_install(monkeypatch, launcher)

    assert launcher.main([]) == 0
    assert launched == [True]


def test_folder_with_spaces_still_opens(launcher, tmp_path, monkeypatch):
    """Caminho normal com espaço não é recusado (só zip e caminho longo)."""
    root = tmp_path / "Ess Intel" / "Previa 9.0"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher, "WINDOWS", True)
    _ready_install(launcher)
    launched = []
    monkeypatch.setattr(launcher, "launch_from_venv", lambda: launched.append(True))
    _no_install(monkeypatch, launcher)

    assert launcher.package_problem() is None
    assert launcher.main([]) == 0
    assert launched == [True]


def test_new_install_in_folder_with_spaces_runs_install_and_opens(
        launcher, tmp_path, monkeypatch):
    """Sem .venv, o caminho com espaço instala (simulado) e abre o app."""
    root = tmp_path / "Ess Intel" / "Previa 9.0"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher, "WINDOWS", True)

    commands = []

    class FakeProcess:
        returncode = 0

        def __init__(self, command, **_kwargs):
            commands.append(command)
            self.stdout = []

        def wait(self):
            return 0

    # Nada de pip/rede: os passos são registrados e devolvem sucesso.
    monkeypatch.setattr(launcher.subprocess, "Popen", FakeProcess)

    installed = []

    def install_without_window():
        installed.append(True)
        return launcher.run_install(lambda *_: None) is None

    monkeypatch.setattr(launcher, "install_with_window", install_without_window)
    launched = []
    monkeypatch.setattr(launcher, "launch_from_venv", lambda: launched.append(True))

    assert launcher.needs_install() is True
    assert launcher.package_problem() is None
    assert launcher.main([]) == 0

    assert installed == [True]
    assert any(command[1:3] == ["-m", "venv"] for command in commands)
    assert any("pip" in command and "install" in command for command in commands)
    assert launcher.marker_path().read_text(encoding="utf-8") == launcher.requirement_hash()
    assert launched == [True]


def test_verificar_reports_zip_problem(launcher, tmp_path, monkeypatch, capsys):
    temp = tmp_path / "Temp"
    root = temp / "x.zip.8bf" / "ESS-Intel"
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(temp))

    assert launcher.main(["--verificar"]) == 0
    assert "Extrair tudo" in capsys.readouterr().out
    assert not (root / ".venv").exists()


def test_verificar_reports_incomplete_package(launcher, tmp_path, monkeypatch, capsys):
    root = tmp_path / "ESS-Intel"
    root.mkdir()
    _use_root(launcher, monkeypatch, root)

    assert launcher.main(["--verificar"]) == 0
    out = capsys.readouterr().out
    assert "incompleto" in out
    assert "app/ess_intel" in out


def test_verificar_reports_long_path_on_windows(launcher, tmp_path, monkeypatch, capsys):
    root = _long_root(tmp_path)
    _make_package(root)
    _use_root(launcher, monkeypatch, root)
    monkeypatch.setattr(launcher, "WINDOWS", True)

    assert launcher.main(["--verificar"]) == 0
    assert "longo demais" in capsys.readouterr().out
    assert not (root / ".venv").exists()
