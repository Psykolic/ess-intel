"""CLI: --import-sde, --distance, --set-home (subprocess com home isolado)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.factories import make_sde_dir, make_sde_zip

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
        timeout=120,
    )


class SdeCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home-dir"

    # ------------------------------------------------------------------ #

    def test_import_then_distance(self) -> None:
        sde_dir = make_sde_dir(self.base)
        result = run_cli(["--import-sde", str(sde_dir)], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SDE test-build-42 importado", result.stdout)

        # home default (JZV-F4) não existe na fixture de teste: aviso claro no stderr
        self.assertIn("ajuste com --set-home", result.stderr)

        # define o home e mede
        result = run_cli(["--set-home", "Home-One"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)

        result = run_cli(["--distance", "Sete"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Sete: 6 jumps do home Home-One", result.stdout)

        result = run_cli(["--distance", "Isolado"], self.home)
        self.assertIn("sem rota por gates", result.stdout)

    def test_import_zip(self) -> None:
        zip_path = make_sde_zip(self.base)
        result = run_cli(["--import-sde", str(zip_path)], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("11 sistemas", result.stdout)

    def test_distance_without_sde_fails(self) -> None:
        result = run_cli(["--distance", "Sete"], self.home)
        self.assertEqual(result.returncode, 5)
        self.assertIn("nenhum SDE importado", result.stderr)

    def test_set_home_recalculates(self) -> None:
        sde_dir = make_sde_dir(self.base)
        run_cli(["--import-sde", str(sde_dir)], self.home)

        result = run_cli(["--distance", "Home-One"], self.home)
        self.assertEqual(result.returncode, 5)  # home default não está no SDE

        result = run_cli(["--set-home", "VinteUm"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("home definido: VinteUm", result.stdout)

        # distâncias agora medidas a partir de VinteUm
        result = run_cli(["--distance", "Sete"], self.home)
        self.assertIn("Sete: 1 jumps do home VinteUm", result.stdout)

        result = run_cli(["--distance", "Home-One"], self.home)
        self.assertIn("Home-One: 7 jumps", result.stdout)

        # prefs persistidas
        prefs = json.loads((self.home / "prefs.json").read_text(encoding="utf-8"))
        self.assertEqual(prefs["home_system"], "VinteUm")

        # troca de volta: recálculo a partir do novo home
        run_cli(["--set-home", "Home-One"], self.home)
        result = run_cli(["--distance", "VinteUm"], self.home)
        self.assertIn("VinteUm: 7 jumps do home Home-One", result.stdout)

    def test_set_home_unknown(self) -> None:
        sde_dir = make_sde_dir(self.base)
        run_cli(["--import-sde", str(sde_dir)], self.home)
        result = run_cli(["--set-home", "Inexistente"], self.home)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("nao encontrado no SDE", result.stderr)

    def test_import_blocked_by_kills(self) -> None:
        sde_dir = make_sde_dir(self.base)
        run_cli(["--import-sde", str(sde_dir)], self.home)

        # injeta kill dependente direto no banco
        import sqlite3

        conn = sqlite3.connect(self.home / "intel.db")
        conn.execute(
            "INSERT INTO kills (killmail_id, system_id, attackers_json, combat_at, "
            "received_at) VALUES (99001, 101, '[]', '2026-11-26T10:00:00Z', "
            "'2026-11-26T10:00:01Z')"
        )
        conn.commit()
        conn.close()

        result = run_cli(["--import-sde", str(sde_dir)], self.home)
        self.assertEqual(result.returncode, 5)
        self.assertIn("dados dependentes", result.stderr)

        result = run_cli(["--import-sde", str(sde_dir), "--force"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("importado", result.stdout)

    def test_print_config_includes_sde(self) -> None:
        sde_dir = make_sde_dir(self.base)
        run_cli(["--import-sde", str(sde_dir)], self.home)
        result = run_cli(["--print-config"], self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["sde"]["build"], "test-build-42")
        self.assertEqual(report["sde"]["systems"], "11")


if __name__ == "__main__":
    unittest.main()
