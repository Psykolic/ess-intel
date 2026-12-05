"""CLI: --scan-logs (relatório dos chatlogs sem alterar o banco)."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.chatlog_factories import build_chatlog

PROJECT_ROOT = Path(__file__).resolve().parents[1]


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


class ScanLogsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.folder = self.base / "Chatlogs"

    def test_scan_reports_files_without_registering(self) -> None:
        build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")

        result = run_cli(["--scan-logs", str(self.folder)], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NEO Intel", result.stdout)
        self.assertIn("Psykolic", result.stdout)
        self.assertIn("utf-16-le", result.stdout)
        self.assertIn("1 arquivo(s) encontrado(s)", result.stdout)

        # o banco existe (bootstrap da 1ª execução) mas NENHUM arquivo foi
        # registrado: scan é relatório, não começa a vigiar nada
        import sqlite3

        conn = sqlite3.connect(self.home / "intel.db")
        try:
            total = conn.execute("SELECT COUNT(*) FROM log_files").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(total, 0)

    def test_scan_multiple_accounts(self) -> None:
        build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")
        dari = [
            "\t-------------------------------------------------------------",
            "\tChannel ID:      'intel.neo'",
            "\tChannel Name:    'NEO Intel'",
            "\tListener:        Dari Ordadre",
            "\tSession started: 2026.11.26 13:00:00",
            "\t-------------------------------------------------------------",
        ]
        build_chatlog(self.folder / "Intel_Neo_Dari_20261126100100.txt", header=dari)

        result = run_cli(["--scan-logs", str(self.folder)], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2 arquivo(s) encontrado(s)", result.stdout)

    def test_scan_missing_folder(self) -> None:
        result = run_cli(["--scan-logs", str(self.base / "nao-existe")], self.home)
        self.assertEqual(result.returncode, 4)
        self.assertIn("pasta nao encontrada", result.stderr)

    def test_scan_without_folder_and_without_prefs(self) -> None:
        # sem prefs.log_folder e sem pasta padrão existente: erro claro
        result = run_cli(["--scan-logs"], self.home)
        self.assertEqual(result.returncode, 4)


if __name__ == "__main__":
    unittest.main()
