"""F3 do ESS-Intel: dados do dashboard sem toolkit (coleta + resumo)."""

import ast
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from evetimer.core.metrics import _aggregate_fleet
from evetimer.services import dashboard_model as dm
from evetimer.services.dashboard_text import member_table_rows, wallet_card
from evetimer.services.economy import calculate_ess_economy
from evetimer.services.esi_fleet_wallet import summarize_fleet_wallet

ROOT = pathlib.Path(__file__).resolve().parents[1] / "evetimer"
NOW = datetime(2026, 12, 5, 4, 0, 0)


def _stats(cid, name, isk, minutes):
    per_min = {NOW - timedelta(minutes=m): isk / len(minutes) for m in minutes}
    return {"character_id": cid, "name": name, "total_isk": isk, "isk_per_hour": isk,
            "isk_per_min": isk / 60, "duration_s": 3600, "kill_events": len(minutes),
            "bounty_isk_per_minute": per_min, "error": None,
            "session_start": min(per_min), "session_end": max(per_min)}


def _raw(stats, wallets=None, members=None, hours=1):
    members = members if members is not None else [
        {"character_id": s["character_id"], "name": s["name"], "missing": False} for s in stats]
    return {"hours": hours, "since": NOW - timedelta(hours=hours) if hours else None,
            "now": NOW, "members": members, "stats": stats, "wallets": wallets or {},
            "history": False, "index": None, "index_info": None}


class SummaryParity(unittest.TestCase):
    """Mesmos números que o Tk obtém dos mesmos helpers."""

    def setUp(self):
        self.stats = [_stats(1, "Alfa", 10_000_000, [5, 25, 50]),
                      _stats(2, "Beta", 30_000_000, [2, 3])]

    def test_cards_rows_match_tk_helpers(self):
        wallets = {1: {"status": "ok", "summary": {"wallet_credit": 5_000_000, "payout_count": 1}},
                   2: {"status": "indisponível", "summary": None}}
        out = dm.summarize_dashboard(_raw(self.stats, wallets))
        agg = _aggregate_fleet(self.stats)
        eco = calculate_ess_economy(agg["total_isk"], 0.70)
        self.assertEqual(out["cards"]["received"][0], dm._compact_number(eco["payout_net"]))
        self.assertEqual(out["cards"]["ess"][0], dm._compact_number(eco["ess_accrued"]))
        members = _raw(self.stats)["members"]
        observed = summarize_fleet_wallet(members, wallets)
        self.assertEqual(out["cards"]["wallet"], wallet_card(observed, dm._compact_number))
        rows, fleet = member_table_rows(self.stats, wallets, agg, observed, dm._net)
        self.assertEqual((out["rows"], out["fleet_row"]), (rows, fleet))
        self.assertEqual(out["rows"][0]["name"], "Beta")
        self.assertIsNone(out["rows"][0]["payout"])   # Wallet indisponível: sem número

    def test_wallet_card_never_comes_from_gamelog(self):
        out = dm.summarize_dashboard(_raw(self.stats, wallets={}))
        self.assertEqual(out["cards"]["wallet"][0], "—")
        self.assertIsNone(out["fleet_row"]["payout"])
        self.assertNotEqual(out["cards"]["received"][0], "—")

    def test_no_members_is_the_empty_state(self):
        out = dm.summarize_dashboard(_raw([], members=[]))
        self.assertTrue(out["empty"])
        self.assertEqual(out["cards"]["received"], ("—", "sem dados"))
        self.assertEqual(out["cards"]["wallet"], ("—", "sem personagens ESI"))
        self.assertEqual(out["rows"], [])

    def test_missing_gamelog_is_reported_not_counted(self):
        members = [{"character_id": 1, "name": "Alfa", "missing": False},
                   {"character_id": 3, "name": "Gama", "missing": True}]
        stats = self.stats[:1] + [{"character_id": 3, "name": "Gama",
                                   "error": "log não encontrado", "total_isk": 0}]
        out = dm.summarize_dashboard(_raw(stats, members=members))
        self.assertIn("Gama", out["logs_notice"])
        self.assertEqual([r["name"] for r in out["rows"]], ["Alfa"])
        self.assertIn("1 sem Gamelog", out["status"])


class CycleBins(unittest.TestCase):
    def test_bins_of_twenty_minutes_net_last_in_progress(self):
        stats = [_stats(1, "Alfa", 3_000_000, [5, 25, 50])]
        bins = dm.cycle_bins(stats, NOW - timedelta(hours=1), NOW)
        self.assertEqual(len(bins), 4)
        self.assertEqual([b[2] for b in bins], [False, False, False, True])
        self.assertAlmostEqual(sum(b[1] for b in bins), dm._net(3_000_000))
        for start, _v, _p in bins:
            self.assertEqual((NOW - start).total_seconds() % dm.BIN_SECONDS, 0)
        self.assertEqual(dm.cycle_bins(stats, None, NOW), [])

    def test_bins_are_capped(self):
        bins = dm.cycle_bins([], NOW - timedelta(days=30), NOW)
        self.assertEqual(len(bins), dm.MAX_BINS)


class Collect(unittest.TestCase):
    def test_collect_reads_gamelog_and_wallet_with_fake_fetcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "20261205_030000_1.txt"
            stamp = NOW - timedelta(minutes=10)
            log.write_text(
                "  Listener: Alfa\n"
                f"[ {stamp:%Y.%m.%d %H:%M:%S} ] (bounty) <color=0xff00aa00>1.000.000 ISK "
                "added to your next bounty payout\n", encoding="utf-8")
            members = [{"character_id": 1, "name": "Alfa", "log_file": str(log),
                        "missing": False}]
            calls = []

            def fetcher(client_id, cid, since):
                calls.append((cid, since))
                return {"character_id": cid, "status": "ok",
                        "summary": {"wallet_credit": 540_000, "payout_count": 1}}

            with patch.object(dm, "_load_config", return_value={}):
                raw = dm.collect(1, members=members, fetcher=fetcher, now=NOW)
        self.assertEqual(calls, [(1, NOW - timedelta(hours=1))])
        self.assertEqual(raw["stats"][0]["total_isk"], 1_000_000)
        out = dm.summarize_dashboard(raw)
        self.assertEqual(out["cards"]["received"][0], "540.00 K")
        self.assertEqual(out["cards"]["wallet"][0], "540.00 K")

    def test_saved_hours_falls_back_to_24h(self):
        self.assertEqual(dm.saved_hours({"dashboard_hours": 6}), 6)
        self.assertEqual(dm.saved_hours({"dashboard_hours": 5}), 24)
        self.assertEqual(dm.saved_hours({}), 24)


class NoToolkit(unittest.TestCase):
    def test_dashboard_services_import_no_toolkit_nor_ui(self):
        for name in ("dashboard_model.py", "dashboard_text.py"):
            tree = ast.parse((ROOT / "services" / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mod = (node.module if isinstance(node, ast.ImportFrom) else
                       ",".join(a.name for a in node.names) if isinstance(node, ast.Import)
                       else None)
                if mod:
                    self.assertFalse(mod.startswith(("tkinter", "PySide6", "evetimer.ui")),
                                     f"{name}: {mod}")


if __name__ == "__main__":
    unittest.main()
