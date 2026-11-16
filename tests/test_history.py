"""Índice incremental e agregação histórica dos Gamelogs (Fase 2)."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from evetimer.core.metrics import _aggregate_fleet
from evetimer.services import history

BOUNTY = ("[ {ts} ] (bounty) <color=0xff00aa00>{isk} ISK "
          "added to next bounty payout\n")
COMBAT = ("[ {ts} ] (combat) <color=0xff00ffff><b>{dmg}</b>"
          "<font size=10>to</font> <b><color=0xffffffff>{target}</b></font>"
          " - hits\n")
TAKEN = ("[ {ts} ] (combat) <color=0xffcc0000><b>{dmg}</b>"
         "<font size=10>from</font> <b><color=0xffffffff>{target}</b></font>"
         " - hits\n")

DAY = datetime(2026, 11, 10, 0, 0, 0)


def _ts(moment):
    return f"{moment:%Y.%m.%d %H:%M:%S}"


def write_log(path, listener="Alexa Rocker", start=DAY, kills=3, isk=1_000_000,
              bursts=False):
    lines = ["------------------------------------------------------------\n",
             "  Gamelog\n",
             f"  Listener: {listener}\n",
             f"  Session started: {_ts(start)}\n"]
    moment = start
    if bursts:
        for _ in range(7):                     # 7 ondas separadas por 3 s
            lines.append(BOUNTY.format(ts=_ts(moment), isk=isk))
            moment += timedelta(seconds=3)
    for index in range(kills):
        lines.append(BOUNTY.format(ts=_ts(moment), isk=isk))
        lines.append(COMBAT.format(ts=_ts(moment), dmg=100 + index,
                                   target="Serpentis Patroller"))
        lines.append(TAKEN.format(ts=_ts(moment), dmg=10 + index,
                                  target="Serpentis Patroller"))
        moment += timedelta(seconds=10)
    Path(path).write_text("".join(lines), encoding="utf-8")
    return moment


class ScanLog(unittest.TestCase):
    def _scan(self, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.txt")
            write_log(path, **kwargs)
            return history.scan_log(path)

    def test_scan_collects_totals_and_buckets(self):
        record = self._scan(kills=4, isk=2_000_000)
        self.assertEqual(record["listener"], "Alexa Rocker")
        self.assertEqual(record["start"], "2026-11-10T00:00:00")
        self.assertEqual(record["end"], "2026-11-10T00:00:30")
        self.assertEqual(sum(b[0] for b in record["buckets"].values()),
                         8_000_000)
        self.assertEqual(sum(b[1] for b in record["buckets"].values()), 4)
        self.assertEqual(sum(b[3] for b in record["buckets"].values()), 100+101+102+103)
        self.assertEqual(sum(b[4] for b in record["buckets"].values()), 10+11+12+13)
        self.assertEqual(record["enemies"]["Serpentis Patroller"], [406, 4])
        self.assertEqual(record["biggest"], [2_000_000, "2026-11-10T00:00:00"])
        self.assertIn("2026-11-10T00", record["buckets"])

    def test_scan_counts_events_and_bursts(self):
        record = self._scan(kills=0, bursts=True)
        # 7 kills a cada 3 s: 7 eventos de 2 s e 1 burst de 7 ondas.
        self.assertEqual(record["events"], 7)
        self.assertEqual(len(record["bursts"]), 1)
        self.assertEqual(record["bursts"][0][1], 7)          # 7 ondas
        self.assertEqual(record["bursts"][0][2], 18)         # 18 s

    def test_scan_of_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "empty.txt")
            Path(path).write_text("  Gamelog\n  Listener: Nobody\n", encoding="utf-8")
            record = history.scan_log(path)
        self.assertIsNone(record["start"])
        self.assertEqual(record["buckets"], {})


class IncrementalIndex(unittest.TestCase):
    def test_reuses_unchanged_scans_changes_and_drops_missing(self):
        with tempfile.TemporaryDirectory() as logs, \
             tempfile.TemporaryDirectory() as meta:
            index_path = os.path.join(meta, "index.json")
            with patch.object(history, "_INDEX_PATH", index_path):
                write_log(os.path.join(logs, "a.txt"), kills=2)
                write_log(os.path.join(logs, "b.txt"), kills=2,
                          listener="Dari Ordadre")
                progress = {}
                index, info = history.update_index(logs, progress=progress)
                self.assertEqual(info["scanned"], 2)
                self.assertEqual(info["total"], 2)
                self.assertEqual(progress["done"], 2)
                self.assertTrue(os.path.isfile(index_path))

                stats_before = index["files"]["a.txt"]
                index, info = history.update_index(logs, previous=index)
                self.assertEqual(info["scanned"], 0)
                self.assertEqual(info["reused"], 2)
                self.assertEqual(index["files"]["a.txt"], stats_before)

                # Um arquivo alterado e um removido.
                write_log(os.path.join(logs, "a.txt"), kills=5)
                os.remove(os.path.join(logs, "b.txt"))
                index, info = history.update_index(logs, previous=index)
                self.assertEqual(info["scanned"], 1)
                self.assertEqual(info["removed"], 1)
                self.assertEqual(info["total"], 1)
                self.assertNotIn("b.txt", index["files"])

                # Persistido: recarregar não reindexa.
                loaded = history.load_index(index_path)
                index, info = history.update_index(logs, previous=loaded)
                self.assertEqual(info["scanned"], 0)
                self.assertEqual(index["files"]["a.txt"]["listener"], "Alexa Rocker")

    def test_invalid_index_is_discarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "index.json")
            Path(path).write_text('{"version": 999, "files": {}}', encoding="utf-8")
            self.assertEqual(history.load_index(path)["files"], {})
            Path(path).write_text("not json", encoding="utf-8")
            self.assertEqual(history.load_index(path)["files"], {})

    def test_missing_directory_is_harmless(self):
        index, info = history.update_index(os.path.join(tempfile.gettempdir(),
                                                        "nao-existe-evetimer"))
        self.assertEqual(info["total"], 0)
        self.assertEqual(index["files"], {})


class MemberHistory(unittest.TestCase):
    def _index(self, **kwargs):
        with tempfile.TemporaryDirectory() as logs:
            write_log(os.path.join(logs, "a.txt"), **kwargs)
            with patch.object(history, "_INDEX_PATH",
                              os.path.join(logs, "index.json")):
                index, _ = history.update_index(logs)
        return index

    def test_totals_sessions_and_rates(self):
        index = self._index(kills=6, isk=1_000_000)     # 6 kills, 50 s
        stats = history.member_history(index, "Alexa Rocker")
        self.assertFalse(stats.get("error"))
        self.assertEqual(stats["total_isk"], 6_000_000)
        self.assertEqual(stats["bounty_entries"], 6)
        self.assertEqual(stats["files"], 1)
        self.assertEqual(stats["sessions"], 1)
        self.assertEqual(stats["duration_s"], 50)
        self.assertAlmostEqual(stats["isk_per_hour"], 6_000_000 / (50 / 3600))
        self.assertEqual(stats["cycle_count"], 0)
        self.assertEqual(stats["damage_dealt"], 100+101+102+103+104+105)
        self.assertEqual(stats["hits_dealt"], 6)
        # Kills a cada 10 s: cada uma é um evento de 2 s separado.
        self.assertEqual(stats["kill_events"], 6)
        self.assertTrue(stats["hour_isk"])

    def test_since_filters_by_hour(self):
        index = self._index(kills=6, isk=1_000_000)
        since = DAY + timedelta(hours=1)
        stats = history.member_history(index, "Alexa Rocker", since=since)
        self.assertEqual(stats["total_isk"], 0)
        self.assertTrue(stats["error"])       # sem atividade após a janela

    def test_unknown_listener(self):
        index = self._index()
        stats = history.member_history(index, "Ninguém")
        self.assertTrue(stats["error"])

    def test_identical_file_copy_is_counted_once(self):
        with tempfile.TemporaryDirectory() as logs:
            write_log(os.path.join(logs, "a.txt"), kills=3)
            write_log(os.path.join(logs, "copia.txt"), kills=3)   # mesmo span
            with patch.object(history, "_INDEX_PATH",
                              os.path.join(logs, "index.json")):
                index, info = history.update_index(logs)
            self.assertEqual(info["total"], 2)
            stats = history.member_history(index, "Alexa Rocker")
        self.assertEqual(stats["files"], 1)
        self.assertEqual(stats["total_isk"], 3_000_000)

    def test_fleet_history_keeps_identity(self):
        index = self._index()
        members = [{"name": "Alexa Rocker", "character_id": 42}]
        stats = history.fleet_history(index, members)[0]
        self.assertEqual(stats["name"], "Alexa Rocker")
        self.assertEqual(stats["character_id"], 42)
        self.assertEqual(stats["total_isk"], 3_000_000)


class WindowSelection(unittest.TestCase):
    def test_history_windows(self):
        for hours in (24, 72):
            self.assertTrue(history.use_history(hours), hours)
        for hours in (0, 1, 6):
            self.assertFalse(history.use_history(hours), hours)
        self.assertFalse(history.use_history(None))


class HistoryWindow(unittest.TestCase):
    """O índice só considera os Gamelogs dos últimos 3 dias."""

    def test_files_outside_the_window_are_skipped_and_pruned(self):
        with tempfile.TemporaryDirectory() as logs, \
             tempfile.TemporaryDirectory() as meta:
            novo = os.path.join(logs, "novo.txt")
            velho = os.path.join(logs, "velho.txt")
            write_log(novo, kills=2)
            write_log(velho, kills=5)
            antigo = (DAY - timedelta(days=10)).timestamp()
            os.utime(velho, (antigo, antigo))
            with patch.object(history, "_INDEX_PATH",
                              os.path.join(meta, "index.json")):
                progress = {}
                index, info = history.update_index(logs, progress=progress)
                self.assertEqual(info["total"], 1)
                self.assertEqual(info["skipped"], 1)
                self.assertEqual(info["scanned"], 1)
                self.assertEqual(progress["total"], 1)
                self.assertIn("novo.txt", index["files"])
                self.assertNotIn("velho.txt", index["files"])

                # Janela desligada: entra tudo.
                index, info = history.update_index(logs, max_age_hours=None)
                self.assertEqual(info["total"], 2)
                self.assertEqual(info["skipped"], 0)

                # Voltando para 3 dias, o antigo é removido do índice salvo.
                index, info = history.update_index(logs, previous=index)
                self.assertEqual(info["removed"], 1)
                self.assertNotIn("velho.txt", index["files"])

    def test_member_history_ignores_older_files(self):
        with tempfile.TemporaryDirectory() as logs:
            write_log(os.path.join(logs, "novo.txt"), kills=3)
            velho = os.path.join(logs, "velho.txt")
            write_log(velho, kills=7)
            antigo = (DAY - timedelta(days=10)).timestamp()
            os.utime(velho, (antigo, antigo))
            with patch.object(history, "_INDEX_PATH",
                              os.path.join(logs, "index.json")):
                index, _ = history.update_index(logs)
            stats = history.member_history(index, "Alexa Rocker")
        self.assertEqual(stats["files"], 1)
        self.assertEqual(stats["total_isk"], 3_000_000)


class FleetAggregation(unittest.TestCase):
    def test_kill_events_preferred(self):
        stats = [{"total_isk": 10, "kill_events": 5, "bounty_events": [{}, {}]},
                 {"total_isk": 10, "bounty_events": [{}, {}, {}]}]
        self.assertEqual(_aggregate_fleet(stats)["kills"], 8)


if __name__ == '__main__':
    unittest.main()
