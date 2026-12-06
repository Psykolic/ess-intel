"""Pacote enxuto (regra do dono) e app Qt sem Tk."""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build_preview  # noqa: E402

DEV_MARKERS = ("tests/", "AGENTS.md", "CHANGELOG", "HANDOFF", "verify.sh", "/tools/",
               "pyproject.toml", "Makefile", ".forgejo", ".github")
REPO = Path(__file__).resolve().parents[2]


def _package_arcs() -> list[str]:
    return [arc for _path, arc in build_preview.package_files()]


def test_closure_has_only_runtime_code():
    arcs = _package_arcs()
    assert "app/ess_intel/__main__.py" in arcs
    assert "app/ess_intel/dashboard_page.py" in arcs
    assert "ess/evetimer/services/dashboard_model.py" in arcs
    assert not [a for a in arcs if any(m in a for m in DEV_MARKERS)]
    assert not [a for a in arcs if a.startswith("ess/evetimer/ui/")]   # telas Tk ficam de fora
    assert any(a.endswith("OFL-Inter.txt") for a in arcs)


def test_character_picker_is_in_the_package():
    """A tela de escolha é importada pelo __main__: tem de ir para a prévia."""
    assert "app/ess_intel/character_picker.py" in _package_arcs()


def test_runtime_data_files_are_in_the_package():
    """Schema e ícone lidos por caminho relativo ao módulo vão no zip."""
    arcs = _package_arcs()
    assert "intel/eve_intel/db/schema.sql" in arcs
    assert "intel/eve_intel/ui/assets/check.svg" in arcs
    for icon in ("check-on-accent.svg", "arrow-up.svg", "arrow-down.svg"):
        assert f"intel/eve_intel/ui/assets/{icon}" in arcs


def test_every_runtime_data_file_is_included():
    """Nenhum dado de runtime (ess/, intel/ ou app/) fica fora por esquecimento."""
    arcs = set(_package_arcs())
    roots = (REPO / "app" / "ess_intel", REPO / "ess" / "evetimer",
             REPO / "intel" / "eve_intel")
    missing = []
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix == ".py":
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            arc = build_preview._arc(path)
            if arc not in arcs:
                missing.append(arc)
    assert not missing


def test_preview_zip_has_pyw_launcher_and_no_bat(tmp_path):
    readme = tmp_path / "README.txt"
    readme.write_text("ESS-Intel\n", encoding="utf-8")
    out = tmp_path / "preview.zip"
    names = build_preview.build(out, readme)
    assert "ESS-Intel.pyw" in names
    with zipfile.ZipFile(out) as zf:
        files = zf.namelist()
    assert "ESS-Intel-preview/ESS-Intel.pyw" in files
    assert not [f for f in files if Path(f).suffix.lower() in (".bat", ".cmd")]


def test_build_preview_no_longer_accepts_launcher(tmp_path):
    readme = tmp_path / "README.txt"
    readme.write_text("ESS-Intel\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        build_preview.main([str(tmp_path / "x.zip"), "--readme", str(readme),
                            "--launcher", str(tmp_path / "x.bat")])
    assert exc.value.code != 0


def test_app_never_loads_tkinter():
    code = ("import sys; sys.modules['tkinter'] = None\n"
            "import ess_intel.__main__, ess_intel.main_window, ess_intel.timer_window\n"
            "print('ok')")
    repo = Path(__file__).resolve().parents[2]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PYTHONPATH=os.pathsep.join(str(repo / sub) for sub in ("app", "ess")))
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=env)
    assert result.returncode == 0, result.stderr
