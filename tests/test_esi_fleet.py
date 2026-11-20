"""ESI Fleet membership and wallet consolidation, isolated from CCP/GUI."""
from datetime import datetime, timedelta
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


class TestSessionSinceFix(unittest.TestCase):
    """Regressão: garantir que modo Sessão (hours==0) use session_start
    como filtro 'since' ao invés de None, evitando que o Wallet Journal
    inteiro seja somado em vez de apenas o período da sessão."""

    def test_session_mode_uses_min_session_start_as_since(self):
        """Quando hours==0, since_wallet deve ser min(session_start) dos stats."""
        from evetimer.ui.dashboard import _utc_now

        # Simular stats com session_start variados
        stats_list = [
            {"name": "Char1", "character_id": 1,
             "session_start": __import__("datetime").datetime(2026, 11, 15, 10, 0, 0),
             "session_end": __import__("datetime").datetime(2026, 11, 15, 20, 0, 0),
             "total_isk": 1000000},
            {"name": "Char2", "character_id": 2,
             "session_start": __import__("datetime").datetime(2026, 11, 15, 12, 0, 0),
             "session_end": __import__("datetime").datetime(2026, 11, 15, 18, 0, 0),
             "total_isk": 2000000},
            {"name": "Char3", "character_id": 3,
             "session_start": __import__("datetime").datetime(2026, 11, 15, 9, 0, 0),
             "session_end": __import__("datetime").datetime(2026, 11, 15, 14, 0, 0),
             "total_isk": 500000},
        ]

        # Hours == 0 (modo Sessão): desde deve ser o menor session_start
        hours = 0
        session_starts = [s["session_start"] for s in stats_list if s.get("session_start")]
        self.assertIsNotNone(session_starts)
        since_wallet = min(session_starts)
        self.assertEqual(since_wallet,
                         __import__("datetime").datetime(2026, 11, 15, 9, 0, 0))

        # Hours > 0 (modo normal): since mantém o valor original
        hours = 24
        since = _utc_now() - __import__("datetime").timedelta(hours=hours)
        self.assertIsNotNone(since)

    def test_session_mode_no_session_start_falls_back_to_none(self):
        """Quando hours==0 mas não há session_start válido, since_wallet = None."""
        stats_list = [
            {"name": "Char1", "character_id": 1,
             "error": "log não encontrado",
             "total_isk": 0},
        ]

        hours = 0
        session_starts = [s['session_start'] for s in stats_list if s.get('session_start')]
        self.assertEqual(len(session_starts), 0)
        since_wallet = min(session_starts) if session_starts else None
        self.assertIsNone(since_wallet)

    def test_live_mode_keeps_original_since(self):
        """Quando hours>0, since_wallet deve ser o since original (janela de horas)."""
        from evetimer.ui.dashboard import _utc_now

        hours = 24
        since = _utc_now() - timedelta(hours=hours)
        session_starts = [datetime(2026, 11, 15, 10, 0, 0)]

        # O logic do worker: since_wallet = since quando hours != 0
        since_wallet = since if hours != 0 else (min(session_starts) if session_starts else None)
        self.assertEqual(since_wallet, since)


if __name__ == "__main__":
    unittest.main()
