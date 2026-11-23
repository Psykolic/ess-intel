"""Tabela unica por personagem (#85 parte 3): linhas puras + estrutura da tela."""

import ast
import pathlib
import unittest

from evetimer.core.metrics import _aggregate_fleet
from evetimer.services.esi_fleet_wallet import summarize_fleet_wallet
from evetimer.ui.dashboard_text import damage_items, member_table_rows

ROOT = pathlib.Path(__file__).resolve().parent.parent
RATE = 0.54


def _net(value):
    return value * RATE


def _stats(cid, name, isk, hour, events, damage=0):
    return {"character_id": cid, "name": name, "total_isk": isk, "isk_per_hour": hour,
            "duration_s": 3600, "kill_events": events, "damage_dealt": damage}


def _wallet(credit):
    return {"status": "ok", "summary": {"wallet_credit": credit, "payout_count": 1}}


class MemberRowsTest(unittest.TestCase):
    def setUp(self):
        self.valid = [_stats(1, "Alfa", 1000, 1000, 5, 30), _stats(2, "Beta", 3000, 3000, 7, 90)]
        self.members = [{"character_id": 1}, {"character_id": 2}]
        self.agg = _aggregate_fleet(self.valid)

    def _rows(self, results):
        observed = summarize_fleet_wallet(self.members, results)
        return member_table_rows(self.valid, results, self.agg, observed, _net), observed

    def test_one_row_per_character_sorted_plus_fleet(self):
        (rows, fleet), _ = self._rows({1: _wallet(100), 2: _wallet(300)})
        self.assertEqual([r["name"] for r in rows], ["Beta", "Alfa"])
        self.assertEqual(fleet["name"], "Fleet")
        self.assertEqual(rows[0]["payout"], 300)
        self.assertEqual(rows[1]["events"], 5)

    def test_fleet_totals_match_cards(self):
        (rows, fleet), observed = self._rows({1: _wallet(100), 2: _wallet(300)})
        self.assertAlmostEqual(fleet["net"], _net(self.agg["total_isk"]))
        self.assertAlmostEqual(fleet["net"], sum(r["net"] for r in rows))
        self.assertEqual(fleet["events"], sum(r["events"] for r in rows))
        self.assertEqual(fleet["payout"], float(observed["wallet_credit"]))
        self.assertEqual(fleet["payout"], 400)

    def test_character_without_esi_shows_none(self):
        (rows, fleet), _ = self._rows({2: _wallet(300), 1: {"status": "indisponível", "summary": None}})
        by_name = {r["name"]: r for r in rows}
        self.assertIsNone(by_name["Alfa"]["payout"])
        self.assertEqual(by_name["Beta"]["payout"], 300)
        self.assertEqual(fleet["payout"], 300)

    def test_no_esi_at_all_fleet_payout_none(self):
        (rows, fleet), _ = self._rows({})
        self.assertTrue(all(r["payout"] is None for r in rows))
        self.assertIsNone(fleet["payout"])

    def test_payout_never_uses_gamelog(self):
        (rows, _), _ = self._rows({1: _wallet(7), 2: _wallet(9)})
        self.assertEqual(sorted(r["payout"] for r in rows), [7, 9])

    def test_damage_items_ranked(self):
        items = damage_items(self.valid, ["a", "b"])
        self.assertEqual(items, [("Beta", 90, "a"), ("Alfa", 30, "b")])


class ScreenStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = (ROOT / "evetimer/ui/dashboard.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.src)

    def _calls(self, name):
        return [n for n in ast.walk(self.tree) if isinstance(n, ast.Call)
                and getattr(n.func, "id", None) == name]

    def test_single_table_replaces_isk_and_damage_bars(self):
        self.assertEqual(len(self._calls("_MemberTable")), 1)
        self.assertNotIn("bar_isk", self.src)
        self.assertNotIn("bar_dmg", self.src)
        self.assertNotIn("ISK por personagem", self.src)

    def test_damage_chart_still_available_in_combat_detail(self):
        bars = self._calls("_BarChart")
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].args[1].value, "⚔ Dano por personagem")
        self.assertIn("damage_items(valid_stats", self.src)

    def test_timeline_and_heatmap_stay(self):
        self.assertEqual(len(self._calls("_TimelineChart")), 1)
        self.assertEqual(len(self._calls("_HeatmapChart")), 1)


if __name__ == "__main__":
    unittest.main()
