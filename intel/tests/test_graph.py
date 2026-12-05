"""Grafo BFS: 5º jump incluído, 6º fora, inter-regional, sem rota, caminho."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.sde import StargateGraph, graph_from_db, import_sde, in_range
from tests.factories import (
    HOME_ID,
    LAST_IN_RANGE_ID,
    REGION_A,
    REGION_B,
    SIXTH_ID,
    make_sde_dir,
)


class BfsTest(unittest.TestCase):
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

    def _imported_graph(self) -> StargateGraph:
        import_sde(self.conn, self.sde_dir)
        return graph_from_db(self.conn)

    # ------------------------------------------------------------------ #

    def test_home_distance_zero(self) -> None:
        graph = self._imported_graph()
        distances = graph.distances_from(HOME_ID)
        self.assertEqual(distances[HOME_ID], 0)

    def test_fifth_jump_included_sixth_excluded(self) -> None:
        prefs = Preferences(min_jumps=0, max_jumps=5)
        graph = self._imported_graph()
        distances = graph.distances_from(HOME_ID)

        self.assertEqual(distances[LAST_IN_RANGE_ID], 5)
        self.assertTrue(in_range(distances, LAST_IN_RANGE_ID, prefs.min_jumps, prefs.max_jumps))
        self.assertEqual(distances[SIXTH_ID], 6)
        self.assertFalse(in_range(distances, SIXTH_ID, prefs.min_jumps, prefs.max_jumps))

    def test_limits_inclusive(self) -> None:
        graph = self._imported_graph()
        distances = graph.distances_from(HOME_ID)
        # faixa 3-5: 3 e 5 inclusivos
        self.assertTrue(in_range(distances, 104, 3, 5))  # 3 jumps
        self.assertTrue(in_range(distances, 106, 3, 5))  # 5 jumps
        self.assertFalse(in_range(distances, 102, 3, 5))  # 1 jump
        self.assertFalse(in_range(distances, 107, 3, 5))  # 6 jumps

    def test_inter_regional_paths_computed_before_region_filter(self) -> None:
        graph = self._imported_graph()
        distances = graph.distances_from(HOME_ID)
        self.assertEqual(distances[201], 7)  # região B alcançada via gate
        self.assertEqual(distances[203], 9)

        region_b = {
            row["system_id"]
            for row in self.conn.execute(
                "SELECT system_id FROM systems WHERE region_id = ?", (REGION_B,)
            )
        }
        self.assertIn(203, region_b)
        self.assertIsNotNone(distances[203])

    def test_region_a_set(self) -> None:
        self._imported_graph()
        systems_a = {
            row["system_id"]
            for row in self.conn.execute(
                "SELECT system_id FROM systems WHERE region_id = ?", (REGION_A,)
            )
        }
        self.assertEqual(systems_a, {101, 102, 103, 104, 105, 106, 107, 300})

    def test_disconnected_system_has_no_route(self) -> None:
        from eve_intel.db.repositories.systems import all_system_ids

        graph = self._imported_graph()
        graph.ensure_nodes(all_system_ids(self.conn))
        distances = graph.distances_from(HOME_ID)
        self.assertIsNone(distances[300])
        self.assertFalse(in_range(distances, 300, 0, 5))

    def test_shortest_path(self) -> None:
        graph = self._imported_graph()
        path = graph.path(HOME_ID, 203)
        self.assertEqual(path, [101, 102, 103, 104, 105, 106, 107, 201, 202, 203])
        self.assertIsNone(graph.path(HOME_ID, 300))

    def test_neighbors(self) -> None:
        graph = self._imported_graph()
        self.assertEqual(graph.neighbors(101), (102,))
        self.assertEqual(graph.neighbors(300), ())
        self.assertEqual(graph.neighbors(106), (105, 107))

    def test_counts(self) -> None:
        graph = self._imported_graph()
        # grafo puro de gates: o isolado (300) só entra com ensure_nodes
        self.assertEqual(graph.node_count, 10)
        self.assertEqual(graph.edge_count, 9)  # cadeia 101..203 (9 ligações)

        self.conn.execute("SELECT system_id FROM systems")
        from eve_intel.db.repositories.systems import all_system_ids

        graph.ensure_nodes(all_system_ids(self.conn))
        self.assertEqual(graph.node_count, 11)


if __name__ == "__main__":
    unittest.main()
