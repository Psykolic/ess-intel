"""Serviços de home: recálculo, troca, distância, erros claros."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.db.repositories.systems import find_system
from eve_intel.sde import import_sde
from eve_intel.sde.service import (
    HomeNotFound,
    SdeNotImported,
    distance_to,
    recompute_distances_for_prefs,
    set_home,
)
from tests.factories import make_sde_dir


class HomeServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        self.database = Database(base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        self.sde_dir = make_sde_dir(base)

    def tearDown(self) -> None:
        self.database.close()

    def _count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # ------------------------------------------------------------------ #

    def test_recompute_without_sde_fails_clearly(self) -> None:
        prefs = Preferences(home_system="Home-One")
        with self.assertRaises(SdeNotImported):
            recompute_distances_for_prefs(self.conn, prefs)

    def test_recompute_unknown_home_fails_clearly(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs = Preferences(home_system="Sistema-Que-Nao-Existe")
        with self.assertRaises(HomeNotFound):
            recompute_distances_for_prefs(self.conn, prefs)

    def test_recompute_persists_distances(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs = Preferences(home_system="Home-One")
        result = recompute_distances_for_prefs(self.conn, prefs)

        self.assertEqual(result.home.name, "Home-One")
        self.assertEqual(result.jumps_to(107), 6)
        self.assertEqual(result.jumps_to(300), None)
        self.assertEqual(self._count("distances"), 11)
        self.assertTrue(result.is_in_range(106, prefs))
        self.assertFalse(result.is_in_range(107, prefs))

    def test_set_home_recalculates_distances(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs = Preferences(home_system="Home-One")
        recompute_distances_for_prefs(self.conn, prefs)

        # troca o home: distâncias passam a ser contadas do novo ponto
        set_home(conn=self.conn, prefs=prefs, name="VinteUm")
        self.assertEqual(prefs.home_system, "VinteUm")

        result = recompute_distances_for_prefs(self.conn, prefs)
        self.assertEqual(result.jumps_to(107), 1)
        self.assertEqual(result.jumps_to(101), 7)
        self.assertEqual(result.jumps_to(300), None)

    def test_set_home_unknown_system_raises(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs = Preferences()
        from eve_intel.sde.reader import SdeReadError

        with self.assertRaises(SdeReadError):
            set_home(conn=self.conn, prefs=prefs, name="Xyz")

    def test_distance_to(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs = Preferences(home_system="Home-One")
        recompute_distances_for_prefs(self.conn, prefs)

        system, distance = distance_to(self.conn, prefs, "Sete")
        self.assertEqual(system.name, "Sete")
        self.assertEqual(distance, 6)

        _, none_distance = distance_to(self.conn, prefs, "Isolado")
        self.assertIsNone(none_distance)

    def test_find_system_by_id_and_name(self) -> None:
        import_sde(self.conn, self.sde_dir)
        by_name = find_system(self.conn, "home-ONE")
        self.assertIsNotNone(by_name)
        by_id = find_system(self.conn, 101)
        self.assertIsNotNone(by_id)
        self.assertEqual(by_name.system_id, by_id.system_id)

    def test_recompute_replaces_previous_home_distances(self) -> None:
        import_sde(self.conn, self.sde_dir)
        prefs_a = Preferences(home_system="Home-One")
        prefs_b = Preferences(home_system="VinteUm")
        recompute_distances_for_prefs(self.conn, prefs_a)
        recompute_distances_for_prefs(self.conn, prefs_b)

        counts = dict(
            self.conn.execute(
                "SELECT home_system_id, COUNT(*) FROM distances GROUP BY home_system_id"
            ).fetchall()
        )
        self.assertEqual(counts.get(101), 11)
        self.assertEqual(counts.get(201), 11)


if __name__ == "__main__":
    unittest.main()
