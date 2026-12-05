"""Fumaça do pacote de prévia: o zip extraído roda longe do repositório.

Monta o zip, extrai num diretório temporário e roda um subprocesso isolado
(``-S``, sem ``PYTHONPATH``/cwd do repositório) que importa o app, cria o
``IntelService`` — banco inicializado a partir do ``schema.sql`` de dentro do
pacote — e encerra o pipeline. Sem rede, sem áudio real e com timeout.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build_preview  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

SMOKE_CODE = r'''
import os
import socket
import sqlite3
import sys
import types
from pathlib import Path

package = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
site_dirs = [Path(item) for item in sys.argv[3:]]

for directory in reversed(site_dirs):
    sys.path.insert(0, str(directory))
sys.path.insert(0, str(package / "app"))

# Áudio real nunca: o mesmo guarda dos conftest.py (o backend pode travar).
multimedia = types.ModuleType("PySide6.QtMultimedia")


class ForbiddenSoundEffect:
    def __init__(self, *args, **kwargs):
        raise AssertionError("o teste de fumaça abriu o áudio real")


multimedia.QSoundEffect = ForbiddenSoundEffect
sys.modules["PySide6.QtMultimedia"] = multimedia

assert not any(str(repo) in path for path in sys.path), sys.path

from PySide6.QtWidgets import QApplication

from ess_intel.paths import add_repo_paths

add_repo_paths()
assert not any(str(repo) in path for path in sys.path), sys.path

app = QApplication.instance() or QApplication(["preview-smoke"])


def no_network(*args, **kwargs):
    raise AssertionError("o teste de fumaça tentou usar a rede")


socket.socket.connect = no_network
socket.create_connection = no_network

from ess_intel.intel_service import IntelService

logs = Path(os.environ["SMOKE_LOGS"])
service = IntelService(folder_resolver=lambda: logs)
try:
    assert service.running, service.reason
    assert service.window is not None
    import ess_intel.intel_service
    import eve_intel.db.connection
    for module in (ess_intel.intel_service, eve_intel.db.connection):
        assert str(module.__file__).startswith(str(package)), module.__file__
    db_file = Path(os.environ["EVE_INTEL_HOME"]) / "intel.db"
    assert db_file.is_file(), db_file
    with sqlite3.connect(db_file) as conn:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "chat_events" in tables, tables
finally:
    finished = service.shutdown()
    app.processEvents()

assert finished, "pipeline não terminou"
print("fumaça ok")
'''


def _site_packages() -> list[str]:
    """``site-packages`` do Python atual (o ``-S`` não processa o ``.pth``)."""
    directories = [path for path in sys.path
                   if path and ("site-packages" in path or "dist-packages" in path)]
    assert directories, sys.path
    return directories


def test_extracted_preview_runs_the_app(tmp_path):
    readme = tmp_path / "README.txt"
    readme.write_text("ESS-Intel\n", encoding="utf-8")
    archive = tmp_path / "preview.zip"
    build_preview.build(archive, readme)

    extract = tmp_path / "extract"
    with zipfile.ZipFile(archive) as zf:
        assert zf.testzip() is None
        zf.extractall(extract)
    package = extract / build_preview.PACKAGE_NAME

    cwd = tmp_path / "cwd"
    cwd.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    logs = tmp_path / "chatlogs"
    logs.mkdir()

    env = dict(os.environ)
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home),
        "LOCALAPPDATA": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "EVE_INTEL_HOME": str(tmp_path / "eve-intel-home"),
        "SMOKE_LOGS": str(logs),
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    for variable in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(variable, None)

    command = [sys.executable, "-S", "-c", SMOKE_CODE, str(package), str(REPO),
               *_site_packages()]
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                            timeout=90)
    assert result.returncode == 0, (
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
