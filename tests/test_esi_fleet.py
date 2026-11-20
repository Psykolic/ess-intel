"""ESI Fleet membership and wallet consolidation, isolated from CCP/GUI."""
from datetime import datetime
from decimal import Decimal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evetimer.services import fleet as f
from evetimer.services import esi_fleet_wallet as w


class FleetESITests(unittest.TestCase):
    def test_character_ids_are_canonical_and_duplicate_ids_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "Gamelog.txt"
            path.write_text("Listener: Alpha\n", encoding="utf-8")
            connected = [
                {"character_id": 12, "name": "Alpha"},
                {"character_id": 12, "name": "Wrong Duplicate"},
                {"character_id": 13, "name": "Beta"},
                {"character_id": 0, "name": "Invalid"},
            ]
            with patch.object(f, "find_latest_log", side_effect=lambda name: str(path)):
                result = f.esi_fleet_members(connected, active_name="Alpha",
                                            active_log=str(path))
            self.assertEqual([m["character_id"] for m in result], [12, 13])
            self.assertFalse(result[0]["missing"])
            self.assertTrue(result[1]["missing"])
            self.assertEqual(result[1]["log_status"], "sem Gamelog")

    def test_only_authorized_characters_are_in_fleet(self):
        with patch.object(f, "list_characters", return_value=[]):
            self.assertEqual(f.esi_fleet_members(active_name="Local Only",
                                                  active_log="fake.txt"), [])
        with patch.object(f, "list_characters", return_value=[
            {"character_id": 99, "name": "Only ESI"}]), \
             patch.object(f, "find_latest_log", return_value=None):
            result = f.esi_fleet_members()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["character_id"], 99)

    def test_fleet_aggregates_net_wallet_without_double_tax(self):
        members = [{"character_id": 1}, {"character_id": 2},
                   {"character_id": 2}, {"character_id": 3}]
        def fetch(_, cid, since):
            if cid == 3:
                raise PermissionError("OAuth expirou")
            values = {1: 14693969.16, 2: 9907869.24}
            rows = [{"id": cid, "date": "2026-11-10T04:29:17Z",
                     "ref_type": "bounty_prizes", "amount": values[cid]},
                    {"id": cid + 100, "date": "2026-11-10T04:29:17Z",
                     "ref_type": "bounty_prize_corporation_tax",
                     "amount": -1632663.0}]
            with patch.object(w, "get_wallet_journal", return_value={
                "rows": rows, "pages": 1, "source": "esi", "expires": 0}):
                return w.fetch_member_wallet("client", cid, since)
        found = w.collect_fleet_wallet("client", members,
                                      since=datetime(2026, 11, 10), fetcher=fetch)
        self.assertEqual(set(found), {1, 2, 3})
        self.assertEqual(found[3]["status"], "indisponível")
        agg = w.summarize_fleet_wallet(members, found)
        self.assertEqual(agg["wallet_credit"], Decimal("24601838.40"))
        self.assertEqual(agg["available"], 2)
        self.assertEqual(agg["unavailable"], 1)
        self.assertFalse(agg["complete"])

    def test_window_and_partial_pagination(self):
        responses = [
            {"rows": [{"id": 1, "date": "2026-11-09T00:00:00Z",
                       "ref_type": "bounty_prizes", "amount": 500}],
             "pages": 4, "source": "esi", "expires": 1},
            {"rows": [{"id": 2, "date": "2026-11-10T02:00:00Z",
                       "ref_type": "bounty_prizes", "amount": 10.25}],
             "pages": 4, "source": "esi", "expires": 1},
            {"rows": [{"id": 2, "date": "2026-11-10T02:00:00Z",
                       "ref_type": "bounty_prizes", "amount": 10.25}],
             "pages": 4, "source": "cache", "expires": 1},
        ]
        with patch.object(w, "get_wallet_journal", side_effect=responses) as fn:
            result = w.fetch_member_wallet("client", 7, datetime(2026, 11, 10))
        self.assertEqual(fn.call_count, 3)
        self.assertEqual(result["status"], "parcial")
        self.assertEqual(result["summary"]["wallet_credit"], Decimal("10.25"))
        self.assertEqual(result["pages_total"], 4)
        with patch.object(w, "get_wallet_journal", side_effect=ConnectionError("offline")):
            failed = w.fetch_member_wallet("client", 7)
        self.assertEqual(failed["status"], "indisponível")
        self.assertIsNone(failed["summary"])

    def test_no_wallet_calls_when_fleet_empty(self):
        fetcher = lambda *args: self.fail("wallet accessed for empty fleet")
        self.assertEqual(w.collect_fleet_wallet("client", [], fetcher=fetcher), {})
        self.assertTrue(w.summarize_fleet_wallet([], {})["complete"])


if __name__ == "__main__":
    unittest.main()


class FleetWalletAge(unittest.TestCase):
    """O painel usa o dado mais antigo da frota e o cache que vira primeiro."""

    def test_summary_keeps_oldest_stamp_and_soonest_refresh(self):
        from evetimer.services.esi_fleet_wallet import summarize_fleet_wallet
        members = [{"character_id": 1}, {"character_id": 2}]
        results = {
            1: {"status": "disponível", "data_at": 2000.0, "refresh_at": 5000.0,
                "summary": {"wallet_credit": 10, "payout_count": 1}},
            2: {"status": "disponível", "data_at": 1000.0, "refresh_at": 4000.0,
                "summary": {"wallet_credit": 20, "payout_count": 1}},
        }
        out = summarize_fleet_wallet(members, results)
        self.assertEqual(out["data_at"], 1000.0)
        self.assertEqual(out["refresh_at"], 4000.0)

    def test_summary_without_stamps_stays_none(self):
        from evetimer.services.esi_fleet_wallet import summarize_fleet_wallet
        out = summarize_fleet_wallet([{"character_id": 1}], {1: {"status": "indisponível"}})
        self.assertIsNone(out["data_at"])
        self.assertIsNone(out["refresh_at"])


class SessionWalletWindowTests(unittest.TestCase):
    """O filtro usado pelo worker nunca transforma Sessão em histórico."""

    def test_session_uses_earliest_session_start(self):
        from evetimer.ui.dashboard import _wallet_window_since
        earliest = datetime(2026, 11, 20, 11, 53, 15)
        stats = [
            {"session_start": datetime(2026, 11, 20, 12, 46, 54)},
            {"session_start": earliest},
            {"error": "sem Gamelog"},
        ]
        self.assertEqual(_wallet_window_since(0, None, stats), earliest)

    def test_session_without_start_uses_empty_available_window(self):
        from evetimer.ui.dashboard import _wallet_window_since
        now = datetime(2026, 11, 20, 16, 51, 1)
        cutoff = _wallet_window_since(0, None, [{"error": "sem Gamelog"}], now=now)
        self.assertEqual(cutoff, now)
        rows = [{"id": 1, "date": "2026-10-21T01:01:39Z",
                 "ref_type": "bounty_prizes", "amount": 19932754995.60}]
        with patch.object(w, "get_wallet_journal", return_value={
            "rows": rows, "pages": 1, "source": "esi", "expires": 0}):
            result = w.fetch_member_wallet("client", 1, cutoff)
        self.assertEqual(result["status"], "disponível")
        self.assertEqual(result["summary"]["wallet_credit"], Decimal("0"))
        self.assertEqual(result["summary"]["payout_count"], 0)

    def test_timed_window_preserves_original_since(self):
        from evetimer.ui.dashboard import _wallet_window_since
        since = datetime(2026, 11, 19, 16, 51, 1)
        stats = [{"session_start": datetime(2026, 11, 20, 11, 53, 15)}]
        self.assertEqual(_wallet_window_since(24, since, stats), since)


if __name__ == "__main__":
    unittest.main()
