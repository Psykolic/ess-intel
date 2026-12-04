"""CLI de manutencao: --version, --init-db, --print-config.

Roda em subprocess para exercitar o bootstrap real (prefs + banco + logging)
com um diretorio de dados isolado via EVE_INTEL_HOME. Nao depende de Qt.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HAS_QT = importlib.util.find_spec("PySide6") is not None


def run_cli(args: list[str], home: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["EVE_INTEL_HOME"] = str(home)
    env.pop("EVE_INTEL_DB", None)
    env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "eve_intel", *args],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@unittest.skipIf(HAS_QT, "PySide6 instalado: o modo sem argumentos abriria uma janela")
class CliWithoutQtTest(unittest.TestCase):
    """Sem PySide6, `python -m eve_intel` deve falhar com codigo claro (3)."""

    def test_bare_invocation_exits_3_with_message(self) -> None:
        with TemporaryDirectory() as tmp:
            result = run_cli([], Path(tmp))
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("PySide6", result.stderr)


class CliMaintenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)

    def test_version(self) -> None:
        result = run_cli(["--version"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("eve_intel", result.stdout)

    def test_init_db_creates_schema(self) -> None:
        result = run_cli(["--init-db"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("banco inicializado", result.stdout)
        self.assertTrue((self.home / "intel.db").exists())

    def test_print_config_reports_prefs_tables_paths(self) -> None:
        result = run_cli(["--print-config"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)

        report = json.loads(result.stdout)
        self.assertIn("0.", report["version"])
        self.assertIn("paths", report)
        self.assertEqual(report["prefs"]["home_system"], "JZV-F4")
        self.assertEqual(
            (report["prefs"]["min_jumps"], report["prefs"]["max_jumps"]), (0, 5)
        )
        self.assertIn("systems", report["tables"])
        self.assertIn("chat_events", report["tables"])

        # primeira execucao cria prefs.json no dir de dados
        self.assertTrue((self.home / "prefs.json").exists())

    def test_print_config_creates_no_gui(self) -> None:
        # executar com DISPLAY vazio nao deve mudar nada: caminho CLI nao toca Qt
        env_extra = dict(os.environ)
        env_extra["EVE_INTEL_HOME"] = str(self.home)
        env_extra["DISPLAY"] = ""
        env_extra["PYTHONPATH"] = str(PROJECT_ROOT)
        result = subprocess.run(
            [sys.executable, "-m", "eve_intel", "--print-config"],
            cwd=str(PROJECT_ROOT),
            env=env_extra,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
