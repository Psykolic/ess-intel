"""Heatmap de atividade de bounty sem toolkit (ESS-Intel F3b 5)."""

import unittest
from datetime import datetime, timedelta
from pathlib import Path

from evetimer.services.activity_heatmap import heatmap_grid

BASE = datetime(2026, 12, 5, 0, 0, 0)


def _stat(**kw):
    stat = {"character_id": 1, "name": "Alfa", "error": None}
    stat.update(kw)
    return stat


class WindowTest(unittest.TestCase):
    def test_window_uses_since_and_now(self):
        raw = {"since": BASE, "now": BASE + timedelta(minutes=10),
               "stats": [_stat()]}
        grid = heatmap_grid(raw)
        self.assertEqual(grid["start"], BASE)
        self.assertEqual(grid["end"], BASE + timedelta(minutes=10))
        self.assertEqual(grid["bucket_s"], 60)
        self.assertEqual(len(grid["rows"][0]["counts"]), 11)
        self.assertEqual(grid["ticks"], [(0, "05/12 00:00"),
                                          (0.5, "05/12 00:05"),
                                          (1, "05/12 00:10")])

    def test_window_falls_back_to_session_bounds(self):
        raw = {"since": None, "now": BASE + timedelta(hours=3), "stats": [
            _stat(session_start=BASE + timedelta(minutes=5),
                  session_end=BASE + timedelta(minutes=15)),
            _stat(character_id=2, name="Beta", session_start=BASE,
                  session_end=BASE + timedelta(minutes=5)),
            _stat(character_id=3, name="Gama", error="log não encontrado",
                  session_start=BASE - timedelta(hours=1),
                  session_end=BASE + timedelta(hours=1)),
        ]}
        grid = heatmap_grid(raw)
        self.assertEqual(grid["start"], BASE)
        self.assertEqual(grid["end"], BASE + timedelta(minutes=15))
        self.assertEqual(grid["bucket_s"], 60)
        self.assertEqual(len(grid["rows"]), 2)       # Gama (error) fica fora

    def test_no_valid_stats_returns_none(self):
        self.assertIsNone(heatmap_grid({"since": BASE, "now": BASE, "stats": []}))
        self.assertIsNone(heatmap_grid({"since": BASE, "now": BASE, "stats": [
            _stat(error="sem atividade")]}))

    def test_zero_duration_returns_none(self):
        raw = {"since": BASE, "now": BASE, "stats": [_stat()]}
        self.assertIsNone(heatmap_grid(raw))
        raw = {"since": None, "stats": [_stat(session_start=BASE, session_end=BASE)]}
        self.assertIsNone(heatmap_grid(raw))

    def test_session_without_bounds_returns_none(self):
        self.assertIsNone(heatmap_grid({"since": None, "stats": [_stat()]}))


class CountingTest(unittest.TestCase):
    def setUp(self):
        self.raw = {"since": BASE, "now": BASE + timedelta(minutes=10),
                    "stats": [_stat()]}

    def test_counts_timestamps_per_bucket_and_levels(self):
        self.raw["stats"][0]["bounty_timestamps"] = [
            BASE + timedelta(seconds=10),
            BASE + timedelta(seconds=20),
            BASE + timedelta(seconds=30),
            BASE + timedelta(seconds=70),
        ]
        grid = heatmap_grid(self.raw)
        row = grid["rows"][0]
        self.assertEqual(row["counts"][:3], [3, 1, 0])
        self.assertEqual(row["levels"][:3], [5, 2, 0])
        self.assertEqual(grid["max"], 3)
        self.assertEqual(row["character_id"], 1)
        self.assertEqual(row["name"], "Alfa")

    def test_hour_kills_land_in_the_bucket_of_the_moment(self):
        self.raw["stats"][0]["hour_kills"] = {BASE + timedelta(seconds=120): 4}
        grid = heatmap_grid(self.raw)
        self.assertEqual(grid["rows"][0]["counts"][2], 4)
        self.assertEqual(grid["rows"][0]["levels"][2], 5)

    def test_timestamp_outside_the_window_is_ignored(self):
        self.raw["stats"][0]["bounty_timestamps"] = [
            BASE - timedelta(seconds=1),
            BASE + timedelta(seconds=601),
            BASE,
        ]
        grid = heatmap_grid(self.raw)
        self.assertEqual(sum(grid["rows"][0]["counts"]), 1)

    def test_missing_fields_never_raise(self):
        raw = {"since": BASE, "now": BASE + timedelta(minutes=5),
               "stats": [{"name": "Sem campos"}]}
        grid = heatmap_grid(raw)
        self.assertEqual(sum(grid["rows"][0]["counts"]), 0)
        self.assertIsNone(grid["rows"][0]["character_id"])
        self.assertIsNone(heatmap_grid(None))
        self.assertIsNone(heatmap_grid({"stats": "não é lista"}))

    def test_buckets_argument_changes_resolution(self):
        raw = {"since": BASE, "now": BASE + timedelta(minutes=10),
               "stats": [_stat()]}
        grid = heatmap_grid(raw, buckets=5)
        self.assertEqual(grid["bucket_s"], 120)
        self.assertEqual(len(grid["rows"][0]["counts"]), 6)


class ToolkitFreeTest(unittest.TestCase):
    def test_module_imports_no_toolkit(self):
        text = Path(__file__).resolve().parents[1].joinpath(
            "evetimer", "services", "activity_heatmap.py").read_text(encoding="utf-8")
        for token in ("tkinter", "PySide6", "evetimer.ui"):
            self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
