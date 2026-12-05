"""CLI do zKillboard: --kills (leitura do banco; sem rede)."""

from __future__ import annotations

import contextlib
import io
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.app import EXIT_NOT_FOUND, EXIT_OK, main

STAMP = datetime(2026, 12, 4, 13, 0, 0, tzinfo=timezone.utc).isoformat()


def run_cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class KillsCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

        self._env = os.environ.get("EVE_INTEL_HOME")
        os.environ["EVE_INTEL_HOME"] = str(self.base / "home")
        self.addCleanup(self._restore_env)

        from eve_intel.db import Database

        database = Database(self.base / "home" / "intel.db")
        conn = database.connect()
        database.init_schema(conn)
        conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        for system_id, name in ((101, "JZV-F4"), (102, "I60-9Q")):
            conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, "
                "sde_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, 0.0, 0.0, -0.1, "test"),
            )
        conn.execute(
            "INSERT INTO kills (killmail_id, system_id, ship_type_id, victim_char_id, "
            "attackers_json, combat_at, received_at, zkill_url) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (5001, 101, 670, 2001, "[]", "2026-12-04T12:00:00Z", STAMP, ""),
        )
        conn.execute(
            "INSERT INTO kills (killmail_id, system_id, ship_type_id, victim_char_id, "
            "attackers_json, combat_at, received_at, zkill_url) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (5002, 102, 671, 2002, "[]", "2026-12-04T14:00:00Z", STAMP,
             "https://zkillboard.com/kill/5002/"),
        )
        conn.execute(
            "INSERT INTO zkill_cursor (id, sequence, last_success, last_attempt, gap_detected) "
            "VALUES (1, 900, ?, ?, 0)",
            (STAMP, STAMP),
        )
        conn.commit()
        database.close()

    def _restore_env(self) -> None:
        if self._env is None:
            os.environ.pop("EVE_INTEL_HOME", None)
        else:
            os.environ["EVE_INTEL_HOME"] = self._env

    def test_list_all_kills_orders_by_combat(self) -> None:
        code, out, _err = run_cli("--kills")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("5002", out)  # combate mais recente primeiro
        self.assertIn("5001", out)
        self.assertIn("JZV-F4", out)
        self.assertLess(out.index("5002"), out.index("5001"))
        # URL padrão do zKillboard quando a fonte não mandou href
        self.assertIn("zkillboard.com/kill/5001", out)

    def test_filter_by_system(self) -> None:
        code, out, _err = run_cli("--kills", "JZV-F4")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("5001", out)
        self.assertNotIn("5002", out)

    def test_system_not_found(self) -> None:
        code, _out, err = run_cli("--kills", "NAO-EXISTE")
        self.assertEqual(code, EXIT_NOT_FOUND)
        self.assertIn("nao encontrado", err)

    def test_cursor_is_visible_in_print_config(self) -> None:
        code, out, _err = run_cli("--print-config")
        self.assertEqual(code, EXIT_OK)
        # tabela de cursor existe e o schema segue com 15 tabelas
        self.assertIn("zkill_cursor", out)


class EmptyKillsCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._env = os.environ.get("EVE_INTEL_HOME")
        os.environ["EVE_INTEL_HOME"] = str(Path(self._tmp.name) / "home")
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        if self._env is None:
            os.environ.pop("EVE_INTEL_HOME", None)
        else:
            os.environ["EVE_INTEL_HOME"] = self._env

    def test_empty_database_message(self) -> None:
        code, out, _err = run_cli("--kills")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("nenhuma kill no banco", out)


if __name__ == "__main__":
    unittest.main()
