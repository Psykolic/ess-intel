"""Pacote enxuto (regra do dono) e app Qt sem Tk."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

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
