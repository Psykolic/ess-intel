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


def test_closure_has_only_runtime_code():
    arcs = [arc for _path, arc in build_preview.package_files()]
    assert "app/ess_intel/__main__.py" in arcs
    assert "app/ess_intel/dashboard_page.py" in arcs
    assert "ess/evetimer/services/dashboard_model.py" in arcs
    assert not [a for a in arcs if any(m in a for m in DEV_MARKERS)]
    assert not [a for a in arcs if a.startswith("ess/evetimer/ui/")]   # telas Tk ficam de fora
    assert any(a.endswith("OFL-Inter.txt") for a in arcs)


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
