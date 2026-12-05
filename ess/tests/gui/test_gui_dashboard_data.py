"""Dashboard com dados validos sob Xvfb: cartoes, tabela, Detalhes e abas (#85)."""

import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import tkinter as tk
from tkinter import ttk

from evetimer.services.esi_finance import summarize_wallet
from evetimer.ui.dashboard import show_dashboard_dialog
from tests.gui.test_gui_smoke import GuiTestCase, _ImmediateThread, _descendants, needs_display

START = datetime(2026, 11, 10, 0, 0, 0)


def _stats(cid, name, isk):
    return {"character_id": cid, "name": name, "total_isk": isk, "isk_per_hour": isk * 3,
            "isk_per_min": isk / 20, "duration_s": 1200, "cycle_count": 1,
            "session_start": START, "session_end": START + timedelta(minutes=20),
            "kill_events": 4, "bounty_events": [1, 2, 3, 4], "bounty_entries": 4,
            "bounty_seconds": 8, "damage_dealt": 5000 * cid, "damage_taken": 100,
            "hits_dealt": 10, "hits_taken": 2, "biggest_bounty": (900, START),
            "enemies": {"Guristas": {"damage": 3000, "hits": 5}}, "named_engaged": ["Boss"],
            "bursts": [], "bounty_isk_per_minute": {START + timedelta(minutes=5): 100}}


@needs_display
class DashboardDataSmoke(GuiTestCase):
    def _open(self):
        members = [{"character_id": 1, "name": "Alfa", "log_file": "a.log", "missing": False,
                    "log_status": "ok"},
                   {"character_id": 2, "name": "Beta", "log_file": "b.log", "missing": True,
                    "log_status": "sem log"}]
        results = {1: _stats(1, "Alfa", 1000000)}
        summary = summarize_wallet([{"id": 10, "date": "2026-11-10T04:29:17Z",
                                     "ref_type": "bounty_prizes", "amount": "500000"}])
        wallet = {1: {"status": "disponível", "summary": summary, "pages_read": 1,
                      "pages_total": 1, "expires": None}}

        def build(*args, **kwargs):
            return dict(results[1])

        with patch("evetimer.ui.dashboard._load_config",
                   return_value={"dashboard_hours": 24, "esi_client_id": "test"}), \
                patch("evetimer.ui.dashboard.history.use_history", return_value=False), \
                patch("evetimer.ui.dashboard.esi_fleet_members", return_value=members), \
                patch("evetimer.ui.dashboard.build_dashboard", side_effect=build), \
                patch("evetimer.ui.dashboard.collect_fleet_wallet", return_value=wallet), \
                patch("evetimer.ui.dashboard.threading.Thread", _ImmediateThread):
            state, dlg = show_dashboard_dialog(self.root, "fake.log", "Alfa")
            deadline = time.monotonic() + 3
            while state["loading"] and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        self.assertFalse(state["loading"])
        self.root.update_idletasks()
        return dlg

    @staticmethod
    def _texts(dlg):
        return [str(w.cget("text")) for w in _descendants(dlg) if isinstance(w, (tk.Label, tk.Button))]

    def test_table_cards_and_details(self):
        dlg = self._open()
        try:
            texts = self._texts(dlg)
            self.assertIn("PAYOUT CONFIRMADO (ESI)", texts)
            self.assertIn("Fleet", texts)          # linha final da tabela
            self.assertIn("Alfa", texts)
            self.assertTrue(any("Log não encontrado: Beta" in t for t in texts))
            tabs = [w for w in _descendants(dlg) if isinstance(w, ttk.Notebook)]
            self.assertEqual(len(tabs), 1)
            self.assertEqual([tabs[0].tab(i, "text") for i in range(tabs[0].index("end"))],
                             ["Economia", "Wallet ESI", "Combate"])
            btn = [w for w in _descendants(dlg) if isinstance(w, tk.Button)
                   and str(w.cget("text")).startswith("Detalhes")][0]
            self.assertEqual(btn.cget("text"), "Detalhes ▸")
            btn.invoke(); self.root.update_idletasks()
            self.assertEqual(btn.cget("text"), "Detalhes ▾")
            texts = self._texts(dlg)
            for label in ("= RECEBIDO LÍQUIDO · 54%", "⚔ Dano por personagem"):
                self.assertTrue(any(label in t for t in texts), label)
            btn.invoke(); self.root.update_idletasks()
            self.assertEqual(btn.cget("text"), "Detalhes ▸")
        finally:
            dlg.destroy()

    def test_member_detail_renders(self):
        dlg = self._open()
        try:
            btn = [w for w in _descendants(dlg) if isinstance(w, tk.Button) and w.cget("text") == "Alfa"][0]
            btn.invoke(); self.root.update_idletasks()
            texts = self._texts(dlg)
            for label in ("= RECEBIDO LÍQUIDO · 54%", "Maior bounty (bruto)", "Entradas de bounty"):
                self.assertTrue(any(label in t for t in texts), label)
        finally:
            dlg.destroy()


if __name__ == "__main__":
    unittest.main()
